package com.cyberlab.android.core

import java.net.URI
import java.security.SecureRandom
import kotlin.math.min
import kotlin.random.Random

/** Exponential backoff with full jitter, capped. Pure + unit-tested. */
class Backoff(
    private val baseMs: Long = 1_000,
    private val maxMs: Long = 30_000,
    private val random: Random = Random.Default,
) {
    var attempt: Int = 0
        private set

    fun nextDelayMs(): Long {
        val exp = min(maxMs, baseMs shl min(attempt, 16))
        attempt++
        // "equal jitter": keep half, randomise the other half - never zero, never above cap
        return exp / 2 + random.nextLong(exp / 2 + 1)
    }

    fun reset() {
        attempt = 0
    }
}

object ServerUrl {
    sealed interface Result {
        data class Ok(val baseUrl: String) : Result
        data class Invalid(val reason: String) : Result
    }

    /**
     * Normalise user input like "192.168.1.20:8443" -> "https://192.168.1.20:8443".
     * Cleartext http:// is only accepted when [allowCleartext] (debug builds, emulator).
     */
    fun normalize(input: String, allowCleartext: Boolean): Result {
        var s = input.trim().trimEnd('/')
        if (s.isEmpty()) return Result.Invalid("Enter the lab server address")
        if (!s.contains("://")) s = "https://$s"
        val uri = try {
            URI(s)
        } catch (e: Exception) {
            return Result.Invalid("Not a valid URL")
        }
        val scheme = uri.scheme?.lowercase()
        if (scheme != "https" && scheme != "http") return Result.Invalid("Only https:// URLs are supported")
        if (scheme == "http" && !allowCleartext) return Result.Invalid("Cleartext http:// is not allowed - use https://")
        if (uri.host.isNullOrBlank()) return Result.Invalid("Missing host name")
        if (!uri.rawPath.isNullOrEmpty() && uri.rawPath != "/") return Result.Invalid("Enter only scheme://host:port")
        if (uri.rawQuery != null || uri.rawFragment != null || uri.rawUserInfo != null) return Result.Invalid("Unexpected URL parts")
        val port = if (uri.port != -1) ":${uri.port}" else ""
        return Result.Ok("$scheme://${uri.host}$port")
    }

    fun toWebSocket(baseUrl: String): String =
        if (baseUrl.startsWith("https://")) "wss://" + baseUrl.removePrefix("https://") else "ws://" + baseUrl.removePrefix("http://")
}

object LabIdentity {
    private const val ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    private val PATTERN = Regex("^LAB-[A-Z0-9]{4,32}$")

    /**
     * Random laboratory identifier. Deliberately NOT derived from IMEI/serial/Android ID:
     * the lab never collects hardware identifiers.
     */
    fun generate(random: java.util.Random = SecureRandom()): String =
        "LAB-" + (1..10).map { ALPHABET[random.nextInt(ALPHABET.length)] }.joinToString("")

    fun isValid(id: String): Boolean = PATTERN.matches(id)
}

object Format {
    fun bytes(n: Long?): String {
        if (n == null) return "—"
        val units = listOf("B", "KB", "MB", "GB", "TB")
        var v = n.toDouble()
        var i = 0
        while (v >= 1024 && i < units.lastIndex) {
            v /= 1024; i++
        }
        return if (i == 0 || v >= 10) "${v.toLong()} ${units[i]}" else String.format(java.util.Locale.US, "%.1f %s", v, units[i])
    }
}
