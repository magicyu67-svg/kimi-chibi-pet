package com.kimi.desktoppet.bridge

import org.json.JSONObject

const val SERVICE_UUID = "f4f8c2a1-6b3d-4e5f-9a7c-2d1b8e6a0c01"
const val STATE_CHARACTERISTIC_UUID = "f4f8c2a1-6b3d-4e5f-9a7c-2d1b8e6a0c02"
const val PAIR_CHARACTERISTIC_UUID = "f4f8c2a1-6b3d-4e5f-9a7c-2d1b8e6a0c03"

enum class ConnectionUiState {
    CONNECTED,
    WAITING,
    DISCONNECTED,
    STOPPED,
    ERROR,
}

private const val FRAME_MAGIC = 0xD7
private const val HEADER_SIZE = 4

data class StatusPacket(
    val state: String,
    val contextUsed: Long?,
    val contextMax: Long?,
    val contextPct: Int?,
    val action: String?,
    val detail: String?,
    val clientId: String?,
    val accessToken: String?,
    val sourceName: String?,
) {
    companion object {
        fun parse(payload: ByteArray): StatusPacket {
            val json = JSONObject(String(payload, Charsets.UTF_8))
            require(json.optInt("v") == 1) { "不支持的数据包版本" }
            val state = json.optString("state")
            require(state in setOf("idle", "running", "success", "permission", "error")) { "未知状态" }
            require(!(state == "running" && (json.has("action") || json.has("detail")))) {
                "工作中数据包不应包含操作步骤"
            }
            return StatusPacket(
                state = state,
                contextUsed = json.optionalLong("context_used"),
                contextMax = json.optionalLong("context_max"),
                contextPct = json.optionalLong("context_pct")?.toInt(),
                action = json.optionalString("action"),
                detail = json.optionalString("detail"),
                clientId = json.optionalString("client_id"),
                accessToken = json.optionalString("access_token"),
                sourceName = json.optionalString("source_name"),
            )
        }
    }
}

private fun JSONObject.optionalLong(key: String): Long? =
    if (has(key) && !isNull(key)) getLong(key) else null

private fun JSONObject.optionalString(key: String): String? =
    if (has(key) && !isNull(key)) getString(key) else null

data class AssemblyResult(
    val payload: ByteArray? = null,
    val error: String? = null,
)

class PacketAssembler {
    private var packetId = -1
    private var chunks: Array<ByteArray?> = emptyArray()
    private var received = 0

    @Synchronized
    fun accept(frame: ByteArray): AssemblyResult {
        if (frame.size <= HEADER_SIZE || (frame[0].toInt() and 0xFF) != FRAME_MAGIC) {
            reset()
            return AssemblyResult(error = "无效分包帧头")
        }
        val id = frame[1].toInt() and 0xFF
        val index = frame[2].toInt() and 0xFF
        val count = frame[3].toInt() and 0xFF
        if (count == 0 || index >= count) {
            reset()
            return AssemblyResult(error = "无效分包序号")
        }
        if (index == 0) {
            packetId = id
            chunks = arrayOfNulls(count)
            received = 0
        } else if (id != packetId || count != chunks.size) {
            reset()
            return AssemblyResult(error = "分包序号不连续")
        }
        if (chunks[index] == null) {
            chunks[index] = frame.copyOfRange(HEADER_SIZE, frame.size)
            received++
        }
        if (received != count) return AssemblyResult()

        val payload = ByteArray(chunks.sumOf { it!!.size })
        var offset = 0
        for (chunk in chunks) {
            System.arraycopy(chunk, 0, payload, offset, chunk!!.size)
            offset += chunk.size
        }
        reset()
        return AssemblyResult(payload = payload)
    }

    private fun reset() {
        packetId = -1
        chunks = emptyArray()
        received = 0
    }
}
