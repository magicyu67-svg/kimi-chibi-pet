package com.kimi.desktoppet.bridge

import android.Manifest
import android.app.Service
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothGatt
import android.bluetooth.BluetoothGattCharacteristic
import android.bluetooth.BluetoothGattServer
import android.bluetooth.BluetoothGattServerCallback
import android.bluetooth.BluetoothGattService
import android.bluetooth.BluetoothManager
import android.bluetooth.le.AdvertiseCallback
import android.bluetooth.le.AdvertiseData
import android.bluetooth.le.AdvertiseSettings
import android.bluetooth.le.BluetoothLeAdvertiser
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Binder
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.ParcelUuid
import android.util.Log
import java.security.SecureRandom
import java.text.SimpleDateFormat
import java.util.ArrayDeque
import java.util.Date
import java.util.Locale
import java.util.UUID
import org.json.JSONObject

class BleServerService : Service() {
    companion object {
        const val ACTION_START_PAIRING = "com.kimi.desktoppet.bridge.action.START_PAIRING"
        const val ACTION_REFRESH_LOCALE = "com.kimi.desktoppet.bridge.action.REFRESH_LOCALE"
        private const val DATA_TIMEOUT_MS = 40_000L
        private const val FRESHNESS_CHECK_MS = 2_000L
    }

    interface Listener {
        fun onConnectionStatus(text: String, state: ConnectionUiState)
        fun onPairingStatus(text: String)
        fun onPacket(packet: StatusPacket, receivedAt: Long)
        fun onStatusCleared()
        fun onLogs(lines: List<String>)
    }

    inner class LocalBinder : Binder() {
        fun attach(listener: Listener) {
            this@BleServerService.listener = listener
            listener.onConnectionStatus(connectionText, connectionState)
            listener.onPairingStatus(pairingText)
            if (connectionState == ConnectionUiState.CONNECTED) {
                lastPacket?.let { listener.onPacket(it, lastPacketReceivedAt) }
            } else if (connectionState == ConnectionUiState.DISCONNECTED || connectionState == ConnectionUiState.ERROR) {
                listener.onStatusCleared()
            }
            listener.onLogs(logLines.toList())
        }

        fun detach(listener: Listener) {
            if (this@BleServerService.listener == listener) {
                this@BleServerService.listener = null
            }
        }
    }

    private val binder = LocalBinder()
    private val mainHandler = Handler(Looper.getMainLooper())
    private val timeFormat = SimpleDateFormat("HH:mm:ss", Locale.getDefault())
    private val assemblers = mutableMapOf<String, PacketAssembler>()
    private val logLines = ArrayDeque<String>()
    private var listener: Listener? = null
    private var bluetoothAdapter: BluetoothAdapter? = null
    private var advertiser: BluetoothLeAdvertiser? = null
    private var advertisingActive = false
    private var gattServer: BluetoothGattServer? = null
    private var started = false
    private var foregroundStarted = false
    private lateinit var notifications: NotificationController
    private var lastNotifiedState: String? = null
    private var connectionText = ""
    private var connectionState = ConnectionUiState.STOPPED
    private var pairingMode = false
    private var pairingCode: String? = null
    private var pairingText = ""
    private val prefs by lazy { getSharedPreferences("pairing", Context.MODE_PRIVATE) }
    private var sourceName = ""
    private val installationId: String by lazy {
        val existing = prefs.getString("installation_id", "") ?: ""
        if (existing.length == 12) {
            existing
        } else {
            val bytes = ByteArray(6)
            SecureRandom().nextBytes(bytes)
            val created = bytes.joinToString("") { "%02x".format(it.toInt() and 0xFF) }
            prefs.edit().putString("installation_id", created).apply()
            created
        }
    }
    private val pairingTimeout = Runnable {
        pairingMode = false
        pairingCode = null
        pairingText = getString(R.string.pairing_expired)
        refreshAdvertising()
        emitPairingStatus()
        appendLog(getString(R.string.log_pairing_expired))
    }
    private var lastPacket: StatusPacket? = null
    private var lastPacketReceivedAt = 0L
    private val connectedDevices = mutableSetOf<String>()
    private var dataDeviceAddress: String? = null
    private val freshnessCheck = object : Runnable {
        override fun run() {
            val age = System.currentTimeMillis() - lastPacketReceivedAt
            if (dataDeviceAddress != null && lastPacketReceivedAt > 0 && age > DATA_TIMEOUT_MS) {
                markDisconnected(getString(R.string.connection_data_timeout))
            }
            mainHandler.postDelayed(this, FRESHNESS_CHECK_MS)
        }
    }

    override fun onCreate() {
        super.onCreate()
        connectionText = getString(R.string.connection_stopped)
        pairingText = getString(R.string.pairing_waiting)
        sourceName = prefs.getString("source_name", "") ?: ""
        notifications = NotificationController(this)
        if (!prefs.getString("access_token", "").isNullOrEmpty()) pairingText = pairedText()
        mainHandler.postDelayed(freshnessCheck, FRESHNESS_CHECK_MS)
    }

    override fun onBind(intent: Intent?): IBinder = binder

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        ensureForeground()
        when (intent?.action) {
            ACTION_START_PAIRING -> enterPairingMode()
            ACTION_REFRESH_LOCALE -> {
                refreshLocalizedUi()
                return START_STICKY
            }
        }
        startBle()
        return START_STICKY
    }

    override fun onUnbind(intent: Intent?): Boolean {
        listener = null
        return super.onUnbind(intent)
    }

    override fun onDestroy() {
        mainHandler.removeCallbacks(freshnessCheck)
        stopBle()
        super.onDestroy()
    }

    private fun hasPermission(permission: String): Boolean =
        Build.VERSION.SDK_INT < 31 || checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED

    private fun pairedText(): String {
        val name = sourceName.trim()
        return if (name.isEmpty()) getString(R.string.pairing_connected)
        else getString(R.string.pairing_connected_source, name)
    }

    private fun clearLastStatus() {
        dataDeviceAddress = null
        lastPacket = null
        lastPacketReceivedAt = 0L
        lastNotifiedState = null
        mainHandler.post { listener?.onStatusCleared() }
    }

    private fun markDisconnected(
        text: String,
        state: ConnectionUiState = ConnectionUiState.DISCONNECTED,
    ) {
        clearLastStatus()
        notifications.showDisconnected()
        ensureAdvertising()
        setConnection(text, state)
    }

    private fun refreshLocalizedUi() {
        notifications = NotificationController(this)
        pairingText = when {
            pairingMode && pairingCode != null -> getString(R.string.pairing_code, pairingCode)
            !prefs.getString("access_token", "").isNullOrEmpty() -> pairedText()
            else -> getString(R.string.pairing_waiting)
        }
        emitPairingStatus()
        val message = when (connectionState) {
            ConnectionUiState.CONNECTED -> getString(R.string.connection_receiving)
            ConnectionUiState.WAITING -> getString(R.string.connection_waiting_computer)
            ConnectionUiState.DISCONNECTED -> getString(R.string.connection_disconnected)
            ConnectionUiState.STOPPED -> getString(R.string.connection_stopped)
            ConnectionUiState.ERROR -> getString(R.string.connection_unavailable)
        }
        setConnection(message, connectionState)
        val packet = lastPacket
        if (connectionState == ConnectionUiState.CONNECTED && packet != null) {
            notifications.update(packet, lastPacketReceivedAt, alert = false)
        } else if (connectionState == ConnectionUiState.DISCONNECTED || connectionState == ConnectionUiState.ERROR) {
            notifications.showDisconnected()
        }
    }

    private fun advertisedUuid(): String {
        val mode = if (pairingMode) "e0a8" else "e0a9"
        return "f4f8c2a1-6b3d-4e5f-$mode-$installationId"
    }

    private fun refreshAdvertising() {
        stopAdvertisingOnly()
        startAdvertising()
    }

    private fun stopAdvertisingOnly() {
        try {
            advertiser?.stopAdvertising(advertiseCallback)
        } catch (_: SecurityException) {
        }
        advertisingActive = false
    }

    private fun ensureAdvertising() {
        if (started && !advertisingActive) startAdvertising()
    }

    private fun startBle() {
        if (started) return
        if (!hasPermission(Manifest.permission.BLUETOOTH_ADVERTISE) ||
            !hasPermission(Manifest.permission.BLUETOOTH_CONNECT)
        ) {
            setConnection(getString(R.string.connection_bluetooth_permission), ConnectionUiState.ERROR)
            return
        }
        try {
            val manager = getSystemService(BluetoothManager::class.java)
            bluetoothAdapter = manager?.adapter
            val adapter = bluetoothAdapter
            if (adapter == null || !adapter.isEnabled) {
                setConnection(getString(R.string.connection_bluetooth_off), ConnectionUiState.ERROR)
                return
            }
            advertiser = adapter.bluetoothLeAdvertiser
            if (advertiser == null) {
                setConnection(getString(R.string.connection_ble_unsupported), ConnectionUiState.ERROR)
                return
            }
            gattServer = manager.openGattServer(this, gattCallback)
            if (gattServer == null) {
                setConnection(getString(R.string.connection_gatt_failed), ConnectionUiState.ERROR)
                return
            }
            started = true
            setConnection(getString(R.string.connection_starting))
            val characteristic = BluetoothGattCharacteristic(
                UUID.fromString(STATE_CHARACTERISTIC_UUID),
                BluetoothGattCharacteristic.PROPERTY_WRITE or BluetoothGattCharacteristic.PROPERTY_WRITE_NO_RESPONSE,
                BluetoothGattCharacteristic.PERMISSION_WRITE,
            )
            val service = BluetoothGattService(
                UUID.fromString(SERVICE_UUID),
                BluetoothGattService.SERVICE_TYPE_PRIMARY,
            )
            service.addCharacteristic(characteristic)
            service.addCharacteristic(
                BluetoothGattCharacteristic(
                    UUID.fromString(PAIR_CHARACTERISTIC_UUID),
                    BluetoothGattCharacteristic.PROPERTY_WRITE,
                    BluetoothGattCharacteristic.PERMISSION_WRITE,
                )
            )
            gattServer?.addService(service)
        } catch (e: SecurityException) {
            stopBle()
            setConnection(getString(R.string.connection_bluetooth_permission), ConnectionUiState.ERROR)
        } catch (e: Exception) {
            stopBle()
            setConnection(
                getString(R.string.connection_start_failed, e.message ?: e.javaClass.simpleName),
                ConnectionUiState.ERROR,
            )
        }
    }

    private fun startAdvertising() {
        if (advertisingActive) return
        try {
            val settings = AdvertiseSettings.Builder()
                .setAdvertiseMode(AdvertiseSettings.ADVERTISE_MODE_LOW_POWER)
                .setTxPowerLevel(AdvertiseSettings.ADVERTISE_TX_POWER_LOW)
                .setConnectable(true)
                .setTimeout(0)
                .build()
            val data = AdvertiseData.Builder()
                .addServiceUuid(ParcelUuid.fromString(advertisedUuid()))
                .setIncludeDeviceName(false)
                .setIncludeTxPowerLevel(false)
                .build()
            advertiser?.startAdvertising(settings, data, advertiseCallback)
            advertisingActive = true
            setConnection(getString(R.string.connection_waiting_computer))
            appendLog(getString(R.string.log_receiver_started))
        } catch (e: SecurityException) {
            stopBle()
            setConnection(getString(R.string.connection_advertising_permission), ConnectionUiState.ERROR)
        }
    }

    private fun stopBle() {
        try {
            if (hasPermission(Manifest.permission.BLUETOOTH_ADVERTISE)) {
                advertiser?.stopAdvertising(advertiseCallback)
            }
            if (hasPermission(Manifest.permission.BLUETOOTH_CONNECT)) {
                gattServer?.close()
            }
        } catch (_: Exception) {
        }
        advertiser = null
        advertisingActive = false
        gattServer = null
        started = false
        pairingMode = false
        pairingCode = null
        mainHandler.removeCallbacks(pairingTimeout)
        pairingText = getString(R.string.pairing_waiting)
        synchronized(assemblers) { assemblers.clear() }
        connectedDevices.clear()
        clearLastStatus()
        notifications.cancelAll()
        if (foregroundStarted) {
            stopForeground(STOP_FOREGROUND_REMOVE)
            foregroundStarted = false
        }
        setConnection(getString(R.string.connection_stopped), ConnectionUiState.STOPPED)
    }

    private val advertiseCallback = object : AdvertiseCallback() {
        override fun onStartSuccess(settingsInEffect: AdvertiseSettings) {
            if (connectedDevices.isEmpty()) setConnection(getString(R.string.connection_waiting_computer))
        }

        override fun onStartFailure(errorCode: Int) {
            advertisingActive = false
            stopBle()
            setConnection(getString(R.string.connection_advertise_failed, errorCode), ConnectionUiState.ERROR)
            appendLog(getString(R.string.log_advertise_failed, errorCode))
        }
    }

    private val gattCallback = object : BluetoothGattServerCallback() {
        override fun onServiceAdded(status: Int, service: BluetoothGattService) {
            if (status == BluetoothGatt.GATT_SUCCESS) {
                startAdvertising()
            } else {
                stopBle()
                setConnection(getString(R.string.connection_gatt_register_failed, status), ConnectionUiState.ERROR)
            }
        }

        override fun onConnectionStateChange(device: BluetoothDevice, status: Int, newState: Int) {
            when (newState) {
                BluetoothGatt.STATE_CONNECTED -> {
                    device.address?.let(connectedDevices::add)
                    if (dataDeviceAddress == null) {
                        setConnection(getString(R.string.connection_waiting_data), ConnectionUiState.WAITING)
                    }
                    appendLog(getString(R.string.log_computer_connected, device.address ?: getString(R.string.unknown_device)))
                }
                BluetoothGatt.STATE_DISCONNECTED -> {
                    val address = device.address
                    address?.let(connectedDevices::remove)
                    address?.let { key ->
                        synchronized(assemblers) {
                            assemblers.remove(key)
                            assemblers.remove("$key:pairing")
                        }
                    }
                    if (address == dataDeviceAddress || connectedDevices.isEmpty()) {
                        markDisconnected(getString(R.string.connection_disconnected))
                    }
                    appendLog(getString(R.string.log_computer_disconnected, address ?: getString(R.string.unknown_device)))
                }
            }
        }

        override fun onCharacteristicWriteRequest(
            device: BluetoothDevice,
            requestId: Int,
            characteristic: BluetoothGattCharacteristic,
            preparedWrite: Boolean,
            responseNeeded: Boolean,
            offset: Int,
            value: ByteArray,
        ) {
            var result = BluetoothGatt.GATT_FAILURE
            if (!preparedWrite && offset == 0) {
                when (characteristic.uuid) {
                    UUID.fromString(PAIR_CHARACTERISTIC_UUID) -> {
                        val assembly = assembleFrame(device, value, ":pairing")
                        if (assembly.payload != null) {
                            result = if (authorizePairing(assembly.payload)) BluetoothGatt.GATT_SUCCESS else BluetoothGatt.GATT_FAILURE
                        } else if (assembly.error == null) {
                            result = BluetoothGatt.GATT_SUCCESS
                        }
                    }
                    UUID.fromString(STATE_CHARACTERISTIC_UUID) -> {
                        val assembly = assembleFrame(device, value, "")
                        if (assembly.error != null) {
                            appendLog(assembly.error)
                        } else if (assembly.payload != null) {
                            try {
                                val packet = StatusPacket.parse(assembly.payload)
                                if (!isAuthorized(packet)) {
                                    pairingText = getString(R.string.pairing_invalid)
                                    emitPairingStatus()
                                    markDisconnected(
                                        getString(R.string.connection_unpaired_rejected),
                                        ConnectionUiState.ERROR,
                                    )
                                    appendLog(getString(R.string.log_unauthorized_write, device.address ?: getString(R.string.unknown_device)))
                                } else {
                                    val receivedAt = System.currentTimeMillis()
                                    lastPacket = packet
                                    lastPacketReceivedAt = receivedAt
                                    dataDeviceAddress = device.address
                                    stopAdvertisingOnly()
                                    val packetSource = packet.sourceName?.trim().orEmpty()
                                    sourceName = packetSource
                                    prefs.edit().putString("source_name", packetSource).apply()
                                    pairingText = pairedText()
                                    emitPairingStatus()
                                    setConnection(getString(R.string.connection_receiving), ConnectionUiState.CONNECTED)
                                    val shouldAlert = packet.state in setOf("success", "permission", "error") &&
                                        lastNotifiedState != packet.state
                                    notifications.update(packet, receivedAt, shouldAlert)
                                    lastNotifiedState = packet.state
                                    appendLog(getString(R.string.log_packet_received, packet.state, assembly.payload.size))
                                    mainHandler.post { listener?.onPacket(packet, receivedAt) }
                                    result = BluetoothGatt.GATT_SUCCESS
                                }
                            } catch (e: Exception) {
                                appendLog(getString(R.string.log_parse_failed, e.message ?: getString(R.string.log_pairing_request_invalid)))
                            }
                        } else {
                            result = BluetoothGatt.GATT_SUCCESS
                        }
                    }
                }
            }
            if (responseNeeded) {
                try {
                    gattServer?.sendResponse(device, requestId, result, 0, null)
                } catch (_: SecurityException) {
                }
            }
        }
    }

    private fun assembleFrame(device: BluetoothDevice, value: ByteArray, suffix: String): AssemblyResult {
        val key = (device.address ?: "unknown") + suffix
        val assembler = synchronized(assemblers) {
            assemblers.getOrPut(key) { PacketAssembler() }
        }
        return assembler.accept(value)
    }

    private fun authorizePairing(payload: ByteArray): Boolean {
        if (!pairingMode || pairingCode == null) return false
        return try {
            val json = JSONObject(String(payload, Charsets.UTF_8))
            val code = json.optString("code")
            val clientId = json.optString("client_id")
            val token = json.optString("access_token")
            if (code != pairingCode || clientId.isBlank() || token.length < 16) {
                appendLog(getString(R.string.log_pairing_code_failed))
                false
            } else {
                prefs.edit()
                    .putString("client_id", clientId)
                    .putString("access_token", token)
                    .apply()
                pairingCode = null
                finishPairing()
                true
            }
        } catch (e: Exception) {
            appendLog(getString(R.string.log_pairing_request_invalid))
            false
        }
    }

    private fun isAuthorized(packet: StatusPacket): Boolean {
        val clientId = prefs.getString("client_id", "") ?: ""
        val token = prefs.getString("access_token", "") ?: ""
        return clientId.isNotEmpty() && token.isNotEmpty() &&
            packet.clientId == clientId && packet.accessToken == token
    }

    private fun enterPairingMode() {
        val restartBle = started
        if (restartBle) stopBle()
        pairingMode = true
        pairingCode = "%06d".format(SecureRandom().nextInt(1_000_000))
        pairingText = getString(R.string.pairing_code, pairingCode)
        mainHandler.removeCallbacks(pairingTimeout)
        mainHandler.postDelayed(pairingTimeout, 60_000)
        if (restartBle) {
            ensureForeground()
            startBle()
        }
        emitPairingStatus()
        appendLog(getString(R.string.log_pairing_waiting))
    }

    private fun finishPairing() {
        if (!pairingMode) return
        pairingMode = false
        pairingText = pairedText()
        mainHandler.removeCallbacks(pairingTimeout)
        refreshAdvertising()
        emitPairingStatus()
        appendLog(getString(R.string.log_pairing_confirmed))
    }

    private fun emitPairingStatus() {
        mainHandler.post { listener?.onPairingStatus(pairingText) }
    }

    private fun ensureForeground() {
        if (foregroundStarted) return
        val notification = notifications.waitingNotification()
        if (Build.VERSION.SDK_INT >= 34) {
            startForeground(
                NotificationController.STATUS_NOTIFICATION_ID,
                notification,
                android.content.pm.ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE,
            )
        } else {
            startForeground(NotificationController.STATUS_NOTIFICATION_ID, notification)
        }
        foregroundStarted = true
    }

    private fun setConnection(text: String, state: ConnectionUiState = ConnectionUiState.WAITING) {
        connectionText = text
        connectionState = state
        mainHandler.post { listener?.onConnectionStatus(text, state) }
    }

    private fun appendLog(message: String) {
        val line = "${timeFormat.format(Date())}  $message"
        synchronized(logLines) {
            logLines.addFirst(line)
            while (logLines.size > 16) logLines.removeLast()
            val snapshot = logLines.toList()
            mainHandler.post { listener?.onLogs(snapshot) }
        }
    }
}
