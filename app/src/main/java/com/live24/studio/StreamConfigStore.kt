package com.live24.studio

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

data class StreamTarget(
    var name: String,
    var platform: String,
    var rtmpUrl: String,
    var streamKey: String,
    var enabled: Boolean = true
) {
    fun fullUrl(): String {
        val base = rtmpUrl.trim()
        val key = streamKey.trim()
        if (base.isEmpty()) return key
        if (key.isEmpty()) return base
        return if (base.endsWith("/") || base.endsWith("=") || base.endsWith("?")) {
            "$base$key"
        } else {
            "$base/$key"
        }
    }

    fun maskedUrl(): String {
        val base = rtmpUrl.trim()
        val key = streamKey.trim()
        if (key.isEmpty()) return base
        val masked = if (key.length <= 4) "****" else key.take(4) + "*".repeat(minOf(10, key.length - 4))
        return if (base.endsWith("/") || base.endsWith("=") || base.endsWith("?")) {
            "$base$masked"
        } else {
            "$base/$masked"
        }
    }
}

data class AppStreamConfig(
    var videoPath: String = "",
    var encodingMode: String = "copy", // "copy" | "encode"
    var orientation: String = "16:9",  // "16:9" | "9:16"
    var resolution: String = "720p",   // "480p" | "720p" | "1080p"
    var fps: Int = 30,
    var videoBitrate: String = "2000k",
    var audioBitrate: String = "128k",
    var autoReconnect: Boolean = true,
    var reconnectDelaySec: Int = 5,
    var targets: MutableList<StreamTarget> = mutableListOf(
        StreamTarget("Facebook Live", "Facebook Live", "rtmps://live-api-s.facebook.com:443/rtmp/", "", true)
    )
)

object PlatformPresets {
    val ordered = linkedMapOf(
        "Facebook Live" to "rtmps://live-api-s.facebook.com:443/rtmp/",
        "YouTube Live" to "rtmp://a.rtmp.youtube.com/live2/",
        "Instagram Live" to "rtmps://live-upload.instagram.com:443/rtmp/",
        "Twitch" to "rtmp://live.twitch.tv/app/",
        "Kick" to "rtmps://fa723fc1b171.global-contribute.live-video.net/app/",
        "Custom RTMP" to ""
    )
}

object StreamConfigStore {
    private const val PREFS = "live24_studio_prefs"
    private const val KEY_JSON = "config_json"

    fun load(ctx: Context): AppStreamConfig {
        val raw = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(KEY_JSON, null)
            ?: return AppStreamConfig()
        return try {
            val o = JSONObject(raw)
            val targets = mutableListOf<StreamTarget>()
            val arr = o.optJSONArray("targets") ?: JSONArray()
            for (i in 0 until arr.length()) {
                val t = arr.getJSONObject(i)
                targets.add(
                    StreamTarget(
                        name = t.optString("name", "Target"),
                        platform = t.optString("platform", "Custom RTMP"),
                        rtmpUrl = t.optString("rtmpUrl", ""),
                        streamKey = t.optString("streamKey", ""),
                        enabled = t.optBoolean("enabled", true)
                    )
                )
            }
            if (targets.isEmpty()) {
                targets.add(StreamTarget("Facebook Live", "Facebook Live", PlatformPresets.ordered["Facebook Live"]!!, "", true))
            }
            AppStreamConfig(
                videoPath = o.optString("videoPath", ""),
                encodingMode = o.optString("encodingMode", "copy"),
                orientation = o.optString("orientation", "16:9"),
                resolution = o.optString("resolution", "720p"),
                fps = o.optInt("fps", 30),
                videoBitrate = o.optString("videoBitrate", "2000k"),
                audioBitrate = o.optString("audioBitrate", "128k"),
                autoReconnect = o.optBoolean("autoReconnect", true),
                reconnectDelaySec = o.optInt("reconnectDelaySec", 5),
                targets = targets
            )
        } catch (_: Exception) {
            AppStreamConfig()
        }
    }

    fun save(ctx: Context, cfg: AppStreamConfig) {
        val o = JSONObject()
        o.put("videoPath", cfg.videoPath)
        o.put("encodingMode", cfg.encodingMode)
        o.put("orientation", cfg.orientation)
        o.put("resolution", cfg.resolution)
        o.put("fps", cfg.fps)
        o.put("videoBitrate", cfg.videoBitrate)
        o.put("audioBitrate", cfg.audioBitrate)
        o.put("autoReconnect", cfg.autoReconnect)
        o.put("reconnectDelaySec", cfg.reconnectDelaySec)
        val arr = JSONArray()
        for (t in cfg.targets) {
            arr.put(JSONObject().apply {
                put("name", t.name)
                put("platform", t.platform)
                put("rtmpUrl", t.rtmpUrl)
                put("streamKey", t.streamKey)
                put("enabled", t.enabled)
            })
        }
        o.put("targets", arr)
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putString(KEY_JSON, o.toString()).apply()
    }

    fun mediaDir(ctx: Context): File {
        val dir = File(ctx.filesDir, "media")
        if (!dir.exists()) dir.mkdirs()
        return dir
    }

    fun buildStreamCommand(cfg: AppStreamConfig): Array<String> {
        val outputs = cfg.targets.filter { it.enabled }.map { it.fullUrl() }
        val args = mutableListOf(
            "-hide_banner", "-loglevel", "info", "-y",
            "-re", "-stream_loop", "-1", "-i", cfg.videoPath,
            "-map", "0:v:0", "-map", "0:a:0?"
        )

        if (cfg.encodingMode == "copy") {
            args += listOf("-c:v", "copy", "-c:a", "copy")
            if (outputs.size > 1) {
                args += listOf("-tag:v", "7", "-tag:a", "10")
            }
        } else {
            val (w, h) = when (cfg.orientation to cfg.resolution) {
                "9:16" to "480p" -> 480 to 854
                "9:16" to "720p" -> 720 to 1280
                "9:16" to "1080p" -> 1080 to 1920
                "16:9" to "480p" -> 854 to 480
                "16:9" to "1080p" -> 1920 to 1080
                else -> 1280 to 720
            }
            val fps = cfg.fps.coerceIn(15, 60)
            val gop = fps * 2
            val vf = "scale=$w:$h:force_original_aspect_ratio=decrease,pad=$w:$h:(ow-iw)/2:(oh-ih)/2:black,setsar=1,format=yuv420p"
            args += listOf(
                "-vf", vf,
                "-c:v", "libx264", "-preset", "ultrafast",
                "-r", fps.toString(), "-g", gop.toString(), "-keyint_min", gop.toString(), "-sc_threshold", "0",
                "-b:v", cfg.videoBitrate, "-maxrate", cfg.videoBitrate, "-bufsize", "4000k",
                "-c:a", "aac", "-b:a", cfg.audioBitrate, "-ar", "44100", "-ac", "2"
            )
        }

        if (outputs.size == 1) {
            args += listOf("-f", "flv", outputs.first())
        } else {
            args += listOf("-flags", "+global_header", "-f", "tee", outputs.joinToString("|") { "[f=flv:onfail=ignore]$it" })
        }
        return args.toTypedArray()
    }
}
