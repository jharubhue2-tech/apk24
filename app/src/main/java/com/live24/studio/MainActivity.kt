package com.live24.studio

import android.Manifest
import android.annotation.SuppressLint
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.OpenableColumns
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.AdapterView
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Spinner
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import com.arthenica.ffmpegkit.FFmpegKit
import com.arthenica.ffmpegkit.FFprobeKit
import com.arthenica.ffmpegkit.ReturnCode
import java.io.File
import java.io.FileOutputStream

class MainActivity : AppCompatActivity() {

    private lateinit var cfg: AppStreamConfig
    private val uiHandler = Handler(Looper.getMainLooper())

    // Views
    private lateinit var phoneContainer: ScrollView
    private lateinit var cloudWebView: WebView
    private lateinit var btnTabPhone: Button
    private lateinit var btnTabCloud: Button

    private lateinit var tvStatusBadge: TextView
    private lateinit var tvUptime: TextView
    private lateinit var tvStats: TextView
    private lateinit var tvVideoName: TextView
    private lateinit var tvBusy: TextView
    private lateinit var tvLogs: TextView
    private lateinit var btnStart: Button
    private lateinit var btnStop: Button
    private lateinit var chkOptimize: CheckBox
    private lateinit var targetsContainer: LinearLayout

    private lateinit var spMode: Spinner
    private lateinit var spOrient: Spinner
    private lateinit var spRes: Spinner
    private lateinit var spBitrate: Spinner

    private var fileUploadCallback: ValueCallback<Array<Uri>>? = null

    private val pickPhoneVideoLauncher = registerForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) importAndPrepareVideo(uri)
    }

    private val webFileChooserLauncher = registerForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { uris ->
        fileUploadCallback?.onReceiveValue(uris.toTypedArray())
        fileUploadCallback = null
    }

    private val notifPermLauncher = registerForActivityResult(ActivityResultContracts.RequestPermission()) { }

    private val stateListener: () -> Unit = {
        uiHandler.post { refreshUi() }
    }

    private val uptimeTick = object : Runnable {
        override fun run() {
            if (StreamRuntimeState.isRunning) {
                val sec = ((System.currentTimeMillis() - StreamRuntimeState.startTimeMs) / 1000L).coerceAtLeast(0L)
                tvUptime.text = String.format("Uptime: %02d:%02d:%02d", sec / 3600, (sec % 3600) / 60, sec % 60)
            } else {
                tvUptime.text = "Uptime: 00:00:00"
            }
            uiHandler.postDelayed(this, 1000L)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        cfg = StreamConfigStore.load(this)

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            if (ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
                notifPermLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
            }
        }

        buildLayout()
        refreshUi()
        renderTargets()
    }

    override fun onResume() {
        super.onResume()
        StreamRuntimeState.register(stateListener)
        uiHandler.post(uptimeTick)
        refreshUi()
    }

    override fun onPause() {
        StreamRuntimeState.unregister(stateListener)
        uiHandler.removeCallbacks(uptimeTick)
        super.onPause()
    }

    private fun dp(v: Int): Int = (v * resources.displayMetrics.density).toInt()

    private fun card(): LinearLayout = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        setBackgroundColor(Color.parseColor("#161B22"))
        setPadding(dp(14), dp(12), dp(14), dp(12))
        layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
            bottomMargin = dp(12)
        }
    }

    private fun label(text: String, sizeSp: Float = 14f, bold: Boolean = false, colorHex: String = "#F0F6FC"): TextView =
        TextView(this).apply {
            this.text = text
            textSize = sizeSp
            setTextColor(Color.parseColor(colorHex))
            if (bold) setTypeface(null, Typeface.BOLD)
        }

    private fun styledBtn(text: String, bgHex: String, onClick: () -> Unit): Button = Button(this).apply {
        this.text = text
        setTextColor(Color.WHITE)
        setBackgroundColor(Color.parseColor(bgHex))
        setTypeface(null, Typeface.BOLD)
        isAllCaps = false
        setOnClickListener { onClick() }
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun buildLayout() {
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.parseColor("#0D1117"))
        }

        // Top Bar
        val header = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(Color.parseColor("#161B22"))
            setPadding(dp(14), dp(12), dp(14), dp(12))
        }
        val titleCol = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
            addView(label("Live24 Studio", 18f, true))
            addView(label("24/7 Social Media Live (Phone + Cloud VPS)", 11f, false, "#8B949E"))
        }
        tvStatusBadge = TextView(this).apply {
            text = "IDLE"
            textSize = 12f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            setBackgroundColor(Color.parseColor("#262E3D"))
            setPadding(dp(12), dp(6), dp(12), dp(6))
        }
        header.addView(titleCol)
        header.addView(tvStatusBadge)
        root.addView(header)

        // Mode Tabs
        val tabBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(dp(12), dp(8), dp(12), dp(8))
        }
        btnTabPhone = styledBtn("Phone 24/7 Live", "#2F81F7") { switchTab(true) }.apply {
            layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply { marginEnd = dp(6) }
        }
        btnTabCloud = styledBtn("Cloud VPS (PC/Phone Off)", "#262E3D") { switchTab(false) }.apply {
            layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply { marginStart = dp(6) }
        }
        tabBar.addView(btnTabPhone)
        tabBar.addView(btnTabCloud)
        root.addView(tabBar)

        // Tab 1: Native Phone 24/7 Live
        phoneContainer = ScrollView(this).apply {
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f)
        }
        val body = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(12), dp(4), dp(12), dp(24))
        }

        // Control Card
        val ctrlCard = card()
        tvUptime = label("Uptime: 00:00:00", 15f, true)
        tvStats = label("Bitrate: -  |  FPS: -  |  Reconnects: 0", 12f, false, "#8B949E")
        tvVideoName = label("Active Video: None", 13f, false, "#58A6FF").apply { setPadding(0, dp(6), 0, dp(4)) }
        tvBusy = label("", 12f, true, "#FBBF24").apply { visibility = View.GONE }
        val btnRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(0, dp(8), 0, 0)
        }
        btnStart = styledBtn("▶ Start 24/7 Live", "#238636") { startStream() }.apply {
            layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply { marginEnd = dp(6) }
        }
        btnStop = styledBtn("■ Stop", "#DA3633") { StreamForegroundService.stopStream(this) }.apply {
            layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply { marginStart = dp(6) }
        }
        btnRow.addView(btnStart)
        btnRow.addView(btnStop)
        ctrlCard.addView(tvUptime)
        ctrlCard.addView(tvStats)
        ctrlCard.addView(tvVideoName)
        ctrlCard.addView(tvBusy)
        ctrlCard.addView(btnRow)
        body.addView(ctrlCard)

        // Video Card
        val vidCard = card()
        vidCard.addView(label("1. Recorded Video (Loops 24/7)", 15f, true))
        chkOptimize = CheckBox(this).apply {
            text = "Auto-Optimize once for 0% CPU Copy Loop (recommended)"
            isChecked = true
            setTextColor(Color.parseColor("#C9D1D9"))
        }
        val btnPick = styledBtn("Pick / Upload Recorded Video", "#2F81F7") {
            pickPhoneVideoLauncher.launch(arrayOf("video/*"))
        }.apply {
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                topMargin = dp(8)
            }
        }
        vidCard.addView(chkOptimize)
        vidCard.addView(btnPick)
        body.addView(vidCard)

        // Targets Card
        val tgtCard = card()
        tgtCard.addView(label("2. Social Media Stream Keys", 15f, true))
        targetsContainer = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val btnAddTarget = styledBtn("+ Add Facebook / YouTube / IG Key", "#238636") {
            showAddTargetDialog()
        }.apply {
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                topMargin = dp(8)
            }
        }
        tgtCard.addView(targetsContainer)
        tgtCard.addView(btnAddTarget)
        body.addView(tgtCard)

        // Quality Card
        val qualCard = card()
        qualCard.addView(label("3. Quality & Orientation", 15f, true))
        spMode = makeSpinner(listOf("copy", "encode"), cfg.encodingMode) { cfg.encodingMode = it; StreamConfigStore.save(this, cfg) }
        spOrient = makeSpinner(listOf("16:9", "9:16"), cfg.orientation) { cfg.orientation = it; StreamConfigStore.save(this, cfg) }
        spRes = makeSpinner(listOf("480p", "720p", "1080p"), cfg.resolution) { cfg.resolution = it; StreamConfigStore.save(this, cfg) }
        spBitrate = makeSpinner(listOf("1500k", "2000k", "2500k", "4000k"), cfg.videoBitrate) { cfg.videoBitrate = it; StreamConfigStore.save(this, cfg) }
        qualCard.addView(label("Encoding Mode (copy = Low Battery)", 12f, false, "#8B949E"))
        qualCard.addView(spMode)
        qualCard.addView(label("Orientation (16:9 Landscape / 9:16 IG)", 12f, false, "#8B949E"))
        qualCard.addView(spOrient)
        qualCard.addView(label("Resolution", 12f, false, "#8B949E"))
        qualCard.addView(spRes)
        qualCard.addView(label("Video Bitrate", 12f, false, "#8B949E"))
        qualCard.addView(spBitrate)
        body.addView(qualCard)

        // Logs Card
        val logCard = card()
        logCard.addView(label("Live Engine Logs", 15f, true))
        tvLogs = label("Ready.", 11f, false, "#CBD5E1").apply {
            typeface = Typeface.MONOSPACE
            setBackgroundColor(Color.parseColor("#090C10"))
            setPadding(dp(10), dp(10), dp(10), dp(10))
        }
        logCard.addView(tvLogs)
        body.addView(logCard)

        phoneContainer.addView(body)
        root.addView(phoneContainer)

        // Tab 2: Cloud VPS WebView (bundles cloud_mobile_app.html)
        cloudWebView = WebView(this).apply {
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f)
            visibility = View.GONE
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.allowFileAccess = true
            settings.mixedContentMode = WebSettings.MIXED_CONTENT_ALWAYS_ALLOW
            webViewClient = WebViewClient()
            webChromeClient = object : WebChromeClient() {
                override fun onShowFileChooser(
                    webView: WebView?,
                    filePathCallback: ValueCallback<Array<Uri>>?,
                    fileChooserParams: FileChooserParams?
                ): Boolean {
                    fileUploadCallback?.onReceiveValue(null)
                    fileUploadCallback = filePathCallback
                    webFileChooserLauncher.launch(arrayOf("video/*"))
                    return true
                }
            }
            loadUrl("file:///android_asset/cloud_mobile_app.html")
        }
        root.addView(cloudWebView)

        setContentView(root)
        switchTab(false)
    }

    private fun switchTab(phoneTab: Boolean) {
        phoneContainer.visibility = if (phoneTab) View.VISIBLE else View.GONE
        cloudWebView.visibility = if (phoneTab) View.GONE else View.VISIBLE
        btnTabPhone.setBackgroundColor(Color.parseColor(if (phoneTab) "#2F81F7" else "#262E3D"))
        btnTabCloud.setBackgroundColor(Color.parseColor(if (phoneTab) "#262E3D" else "#2F81F7"))
    }

    private fun makeSpinner(items: List<String>, current: String, onSelect: (String) -> Unit): Spinner {
        val sp = Spinner(this)
        val adapter = ArrayAdapter(this, android.R.layout.simple_spinner_dropdown_item, items)
        sp.adapter = adapter
        val idx = items.indexOf(current)
        if (idx >= 0) sp.setSelection(idx)
        sp.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            private var first = true
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, position: Int, id: Long) {
                (view as? TextView)?.setTextColor(Color.WHITE)
                if (first) {
                    first = false
                    return
                }
                onSelect(items[position])
            }
            override fun onNothingSelected(parent: AdapterView<*>?) {}
        }
        return sp
    }

    private fun queryDisplayName(uri: Uri): String {
        contentResolver.query(uri, null, null, null, null)?.use { c ->
            val idx = c.getColumnIndex(OpenableColumns.DISPLAY_NAME)
            if (c.moveToFirst() && idx >= 0) {
                return c.getString(idx) ?: "recorded.mp4"
            }
        }
        return "recorded_${System.currentTimeMillis()}.mp4"
    }

    private fun importAndPrepareVideo(uri: Uri) {
        val shouldOpt = chkOptimize.isChecked
        val origName = queryDisplayName(uri).replace(Regex("[^A-Za-z0-9._-]+"), "_")
        StreamRuntimeState.busyTask = "Importing $origName..."
        StreamRuntimeState.addLog(StreamRuntimeState.busyTask)
        refreshUi()

        Thread {
            try {
                val mediaDir = StreamConfigStore.mediaDir(this)
                // Clean older temp media so storage stays small
                mediaDir.listFiles()?.forEach { it.delete() }
                val rawFile = File(mediaDir, origName)
                contentResolver.openInputStream(uri)?.use { inp ->
                    FileOutputStream(rawFile).use { out -> inp.copyTo(out, 262144) }
                } ?: throw IllegalStateException("Cannot read selected video.")

                if (shouldOpt) {
                    StreamRuntimeState.busyTask = "Optimizing $origName for 0% CPU 24/7 loop..."
                    StreamRuntimeState.addLog(StreamRuntimeState.busyTask)
                    StreamRuntimeState.notifyChanged()

                    val optFile = File(mediaDir, "${rawFile.nameWithoutExtension}_live24_opt.mp4")
                    val probe = FFprobeKit.getMediaInformation(rawFile.absolutePath)
                    val hasAudio = probe.mediaInformation?.streams?.any { it.type == "audio" } == true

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

                    val cmd = mutableListOf("-y", "-i", rawFile.absolutePath)
                    if (!hasAudio) cmd += listOf("-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100")
                    cmd += listOf(
                        "-vf", vf,
                        "-c:v", "libx264", "-preset", "ultrafast",
                        "-r", fps.toString(), "-g", gop.toString(), "-keyint_min", gop.toString(), "-sc_threshold", "0",
                        "-b:v", cfg.videoBitrate, "-maxrate", cfg.videoBitrate, "-bufsize", "4000k",
                        "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2"
                    )
                    if (!hasAudio) cmd += "-shortest"
                    cmd += listOf("-movflags", "+faststart", optFile.absolutePath)

                    val sess = FFmpegKit.executeWithArguments(cmd.toTypedArray())
                    if (ReturnCode.isSuccess(sess.returnCode) && optFile.exists()) {
                        rawFile.delete()
                        cfg.videoPath = optFile.absolutePath
                        cfg.encodingMode = "copy"
                        StreamConfigStore.save(this, cfg)
                        StreamRuntimeState.addLog("Optimized & ready: ${optFile.name} (0% CPU copy mode)")
                    } else {
                        cfg.videoPath = rawFile.absolutePath
                        cfg.encodingMode = "encode"
                        StreamConfigStore.save(this, cfg)
                        StreamRuntimeState.addLog("Optimize skipped; using raw file in encode mode.")
                    }
                } else {
                    cfg.videoPath = rawFile.absolutePath
                    val probe = FFprobeKit.getMediaInformation(rawFile.absolutePath)
                    val streams = probe.mediaInformation?.streams ?: emptyList()
                    val vH264 = streams.any { it.type == "video" && it.codec.equals("h264", true) }
                    val aSafe = streams.any { it.type == "audio" && (it.codec.equals("aac", true) || it.codec.equals("mp3", true)) }
                    cfg.encodingMode = if (vH264 && aSafe) "copy" else "encode"
                    StreamConfigStore.save(this, cfg)
                    StreamRuntimeState.addLog("Loaded ${rawFile.name} (mode=${cfg.encodingMode})")
                }
            } catch (e: Exception) {
                StreamRuntimeState.addLog("Import failed: ${e.message}")
            } finally {
                StreamRuntimeState.busyTask = ""
                uiHandler.post {
                    spMode.setSelection(if (cfg.encodingMode == "copy") 0 else 1)
                    refreshUi()
                }
            }
        }.start()
    }

    private fun renderTargets() {
        targetsContainer.removeAllViews()
        for ((idx, t) in cfg.targets.withIndex()) {
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setBackgroundColor(Color.parseColor("#0D1117"))
                setPadding(dp(10), dp(8), dp(10), dp(8))
                layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                    topMargin = dp(6)
                }
            }
            val info = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
                addView(label("${t.name} (${t.platform})", 13f, true))
                addView(label(t.maskedUrl(), 11f, false, "#8B949E"))
            }
            val btnTog = styledBtn(if (t.enabled) "ON" else "OFF", if (t.enabled) "#238636" else "#475569") {
                t.enabled = !t.enabled
                StreamConfigStore.save(this, cfg)
                renderTargets()
            }.apply { layoutParams = LinearLayout.LayoutParams(dp(58), dp(36)).apply { marginEnd = dp(6) } }
            val btnDel = styledBtn("X", "#DA3633") {
                if (cfg.targets.size > 1) {
                    cfg.targets.removeAt(idx)
                    StreamConfigStore.save(this, cfg)
                    renderTargets()
                } else {
                    Toast.makeText(this, "Keep at least 1 platform row", Toast.LENGTH_SHORT).show()
                }
            }.apply { layoutParams = LinearLayout.LayoutParams(dp(44), dp(36)) }
            row.addView(info)
            row.addView(btnTog)
            row.addView(btnDel)
            targetsContainer.addView(row)
        }
    }

    private fun showAddTargetDialog() {
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(18), dp(12), dp(18), dp(6))
        }
        val names = PlatformPresets.ordered.keys.toList()
        val spPlat = Spinner(this).apply {
            adapter = ArrayAdapter(this@MainActivity, android.R.layout.simple_spinner_dropdown_item, names)
        }
        val etLabel = EditText(this).apply { hint = "Label (e.g. Facebook Page)"; setText(names.first()) }
        val etUrl = EditText(this).apply { hint = "RTMP URL"; setText(PlatformPresets.ordered[names.first()]) }
        val etKey = EditText(this).apply {
            hint = "Paste Stream Key"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
        }
        spPlat.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(p0: AdapterView<*>?, p1: View?, pos: Int, p3: Long) {
                val p = names[pos]
                etLabel.setText(p)
                val preset = PlatformPresets.ordered[p] ?: ""
                if (preset.isNotEmpty()) etUrl.setText(preset)
            }
            override fun onNothingSelected(p0: AdapterView<*>?) {}
        }
        box.addView(spPlat)
        box.addView(etLabel)
        box.addView(etUrl)
        box.addView(etKey)

        AlertDialog.Builder(this)
            .setTitle("Add Streaming Target")
            .setView(box)
            .setPositiveButton("Save") { _, _ ->
                val plat = spPlat.selectedItem.toString()
                cfg.targets.add(
                    StreamTarget(
                        name = etLabel.text.toString().ifBlank { plat },
                        platform = plat,
                        rtmpUrl = etUrl.text.toString().trim(),
                        streamKey = etKey.text.toString().trim(),
                        enabled = true
                    )
                )
                StreamConfigStore.save(this, cfg)
                renderTargets()
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun startStream() {
        if (cfg.videoPath.isEmpty() || !File(cfg.videoPath).exists()) {
            Toast.makeText(this, "Pick/Upload a recorded video first!", Toast.LENGTH_LONG).show()
            return
        }
        val active = cfg.targets.filter { it.enabled }
        if (active.isEmpty() || active.any { it.streamKey.isBlank() && it.platform != "Custom RTMP" }) {
            Toast.makeText(this, "Add & enable a valid Stream Key first!", Toast.LENGTH_LONG).show()
            return
        }
        StreamConfigStore.save(this, cfg)
        StreamForegroundService.startStream(this)
    }

    private fun refreshUi() {
        val st = StreamRuntimeState.status
        tvStatusBadge.text = st
        val bg = when (st) {
            "LIVE" -> "#238636"
            "STARTING", "RECONNECTING" -> "#D29922"
            "ERROR" -> "#DA3633"
            else -> "#262E3D"
        }
        tvStatusBadge.setBackgroundColor(Color.parseColor(bg))
        btnStart.isEnabled = !StreamRuntimeState.isRunning
        btnStop.isEnabled = StreamRuntimeState.isRunning
        tvStats.text = "Bitrate: ${StreamRuntimeState.bitrate}  |  FPS: ${StreamRuntimeState.fps}  |  Reconnects: ${StreamRuntimeState.reconnects}"
        tvVideoName.text = "Active Video: ${if (cfg.videoPath.isNotEmpty()) File(cfg.videoPath).name else "None"} (${cfg.encodingMode})"

        if (StreamRuntimeState.busyTask.isNotEmpty()) {
            tvBusy.visibility = View.VISIBLE
            tvBusy.text = StreamRuntimeState.busyTask
        } else {
            tvBusy.visibility = View.GONE
        }

        val logs = StreamRuntimeState.getLogsText()
        tvLogs.text = if (logs.isNotEmpty()) logs else "Ready."
    }
}
