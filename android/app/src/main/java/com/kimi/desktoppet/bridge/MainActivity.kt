package com.kimi.desktoppet.bridge

import android.Manifest
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.ServiceConnection
import android.content.pm.PackageManager
import android.content.res.ColorStateList
import android.graphics.Color
import android.os.Build
import android.os.Bundle
import android.os.IBinder
import android.view.View
import android.widget.ProgressBar
import android.widget.TextView
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.updatePadding
import com.google.android.material.button.MaterialButton
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

class MainActivity : AppCompatActivity(), BleServerService.Listener {
    private lateinit var connectionContainer: View
    private lateinit var connectionDot: View
    private lateinit var connectionStatus: TextView
    private lateinit var pairingStatus: TextView
    private lateinit var stateText: TextView
    private lateinit var actionText: TextView
    private lateinit var contextPercent: TextView
    private lateinit var contextText: TextView
    private lateinit var contextProgress: ProgressBar
    private lateinit var updatedText: TextView
    private lateinit var logText: TextView
    private var bound = false
    private var binding = false
    private var receiving = false
    private var activityDestroyed = false
    private val timeFormat = SimpleDateFormat("HH:mm:ss", Locale.getDefault())

    private val permissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) {
        if (hasBluetoothPermissions()) startReceiver(requestPermissions = false)
        else renderConnection(getString(R.string.connection_permission_missing), ConnectionUiState.ERROR)
    }

    private val serviceConnection = object : ServiceConnection {
        override fun onServiceConnected(name: ComponentName?, binder: IBinder?) {
            binding = false
            if (activityDestroyed || !receiving) {
                bound = true
                unbindReceiver()
                return
            }
            bound = true
            (binder as BleServerService.LocalBinder).attach(this@MainActivity)
        }

        override fun onServiceDisconnected(name: ComponentName?) {
            bound = false
            binding = true
            renderConnection(getString(R.string.connection_service_stopped), ConnectionUiState.DISCONNECTED)
            onStatusCleared()
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        activityDestroyed = false
        setContentView(R.layout.activity_main)
        connectionContainer = findViewById(R.id.connectionContainer)
        connectionDot = findViewById(R.id.connectionDot)
        connectionStatus = findViewById(R.id.connectionStatus)
        pairingStatus = findViewById(R.id.pairingStatus)
        stateText = findViewById(R.id.stateText)
        actionText = findViewById(R.id.actionText)
        contextPercent = findViewById(R.id.contextPercent)
        contextText = findViewById(R.id.contextText)
        contextProgress = findViewById(R.id.contextProgress)
        updatedText = findViewById(R.id.updatedText)
        logText = findViewById(R.id.logText)

        val content = findViewById<View>(R.id.contentContainer)
        val initialTop = content.paddingTop
        val initialBottom = content.paddingBottom
        ViewCompat.setOnApplyWindowInsetsListener(content) { view, insets ->
            val systemBars = insets.getInsets(WindowInsetsCompat.Type.systemBars())
            view.updatePadding(top = initialTop + systemBars.top, bottom = initialBottom + systemBars.bottom)
            insets
        }
        ViewCompat.requestApplyInsets(content)

        findViewById<MaterialButton>(R.id.languageButton).setOnClickListener {
            AppLocale.toggle(this)
            if (receiving) {
                startService(Intent(this, BleServerService::class.java).apply {
                    action = BleServerService.ACTION_REFRESH_LOCALE
                })
            }
        }
        findViewById<MaterialButton>(R.id.startButton).setOnClickListener { startReceiver() }
        findViewById<MaterialButton>(R.id.stopButton).setOnClickListener { stopReceiver() }
        findViewById<MaterialButton>(R.id.pairButton).setOnClickListener { startPairing() }
        startReceiver()
    }

    override fun onDestroy() {
        activityDestroyed = true
        unbindReceiver()
        super.onDestroy()
    }

    private fun bluetoothPermissions(): Array<String> =
        if (Build.VERSION.SDK_INT >= 31) {
            arrayOf(Manifest.permission.BLUETOOTH_ADVERTISE, Manifest.permission.BLUETOOTH_CONNECT)
        } else {
            emptyArray()
        }

    private fun requiredPermissions(): Array<String> = bluetoothPermissions() +
        if (Build.VERSION.SDK_INT >= 33) arrayOf(Manifest.permission.POST_NOTIFICATIONS) else emptyArray()

    private fun hasBluetoothPermissions(): Boolean = bluetoothPermissions().all {
        checkSelfPermission(it) == PackageManager.PERMISSION_GRANTED
    }

    private fun startReceiver(requestPermissions: Boolean = true) {
        val missingPermissions = requiredPermissions().filter {
            checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED
        }
        if (requestPermissions && missingPermissions.isNotEmpty()) {
            permissionLauncher.launch(missingPermissions.toTypedArray())
        }
        if (!hasBluetoothPermissions()) {
            if (!requestPermissions) renderConnection(getString(R.string.connection_permission_missing), ConnectionUiState.ERROR)
            return
        }
        receiving = true
        startService(Intent(this, BleServerService::class.java))
        if (!bound && !binding) {
            binding = true
            val didBind = runCatching {
                bindService(
                    Intent(this, BleServerService::class.java),
                    serviceConnection,
                    Context.BIND_AUTO_CREATE,
                )
            }.getOrDefault(false)
            if (!didBind) binding = false
        }
    }

    private fun stopReceiver() {
        receiving = false
        unbindReceiver()
        stopService(Intent(this, BleServerService::class.java))
        renderConnection(getString(R.string.connection_stopped), ConnectionUiState.STOPPED)
        clearStatus(getString(R.string.connection_stopped))
    }

    private fun unbindReceiver() {
        if (binding || bound) {
            runCatching { unbindService(serviceConnection) }
        }
        binding = false
        bound = false
    }

    override fun onConnectionStatus(text: String, state: ConnectionUiState) {
        renderConnection(text, state)
    }

    override fun onPairingStatus(text: String) {
        pairingStatus.text = text
    }

    private fun startPairing() {
        startReceiver()
        if (hasBluetoothPermissions()) {
            startService(Intent(this, BleServerService::class.java).apply {
                action = BleServerService.ACTION_START_PAIRING
            })
        }
    }

    private fun renderConnection(text: String, state: ConnectionUiState) {
        val (textColor, backgroundColor) = when (state) {
            ConnectionUiState.CONNECTED -> R.color.connected_text to R.color.connected_bg
            ConnectionUiState.WAITING -> R.color.waiting_text to R.color.waiting_bg
            ConnectionUiState.DISCONNECTED, ConnectionUiState.ERROR ->
                R.color.disconnected_text to R.color.disconnected_bg
            ConnectionUiState.STOPPED -> R.color.stopped_text to R.color.stopped_bg
        }
        val foreground = ContextCompat.getColor(this, textColor)
        connectionStatus.text = text
        connectionStatus.setTextColor(foreground)
        connectionContainer.backgroundTintList = ColorStateList.valueOf(ContextCompat.getColor(this, backgroundColor))
        connectionDot.backgroundTintList = ColorStateList.valueOf(foreground)
    }

    override fun onStatusCleared() {
        clearStatus(getString(R.string.state_disconnected))
    }

    private fun clearStatus(label: String) {
        stateText.text = label
        stateText.setTextColor(Color.parseColor("#FF667085"))
        actionText.text = ""
        actionText.visibility = View.GONE
        contextPercent.text = "—"
        contextText.text = getString(R.string.context_waiting)
        contextProgress.progress = 0
        contextProgress.contentDescription = getString(R.string.context_waiting)
        updatedText.text = getString(R.string.updated_waiting)
    }

    override fun onPacket(packet: StatusPacket, receivedAt: Long) {
        val (label, color) = when (packet.state) {
            "running" -> getString(R.string.state_running) to "#FF2563EB"
            "success" -> getString(R.string.state_success) to "#FF15803D"
            "permission" -> getString(R.string.state_permission) to "#FFDC2626"
            "error" -> getString(R.string.state_error) to "#FFB91C1C"
            else -> getString(R.string.state_idle) to "#FF667085"
        }
        stateText.text = label
        stateText.setTextColor(Color.parseColor(color))
        val message = listOfNotNull(packet.action, packet.detail)
            .filter { it.isNotBlank() }
            .joinToString("\n")
        actionText.text = message
        actionText.visibility = if (message.isEmpty()) View.GONE else View.VISIBLE

        val pct = packet.contextPct ?: if (packet.contextUsed != null && packet.contextMax != null && packet.contextMax > 0) {
            (packet.contextUsed * 100 / packet.contextMax).toInt()
        } else {
            null
        }
        if (pct != null) {
            contextPercent.text = "$pct%"
            contextText.text = if (packet.contextUsed != null && packet.contextMax != null) {
                "%,d / %,d tokens".format(packet.contextUsed, packet.contextMax)
            } else {
                getString(R.string.context_no_exact_tokens)
            }
            contextProgress.progress = pct.coerceIn(0, 100)
            contextProgress.contentDescription = getString(R.string.context_usage_description, pct)
        } else {
            contextPercent.text = "—"
            contextText.text = getString(R.string.context_waiting)
            contextProgress.progress = 0
            contextProgress.contentDescription = getString(R.string.context_waiting)
        }
        updatedText.text = getString(R.string.updated_at, timeFormat.format(Date(receivedAt)))
    }

    override fun onLogs(lines: List<String>) {
        logText.text = if (lines.isEmpty()) getString(R.string.log_empty) else lines.joinToString("\n")
    }
}
