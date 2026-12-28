package com.salarytracker.app

import android.annotation.SuppressLint
import android.app.Activity
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.provider.MediaStore
import android.webkit.JavascriptInterface
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.FileProvider
import java.io.File

class MainActivity : AppCompatActivity() {

    private lateinit var webView: WebView
    private var fileUploadCallback: ValueCallback<Array<Uri>>? = null
    private var cameraOutputUri: Uri? = null

    private val fileChooserLauncher = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { result ->
        val cb = fileUploadCallback
        fileUploadCallback = null
        if (cb == null) return@registerForActivityResult

        if (result.resultCode == Activity.RESULT_OK) {
            val data = result.data
            val clip = data?.clipData
            val uris = mutableListOf<Uri>()
            if (clip != null) {
                for (i in 0 until clip.itemCount) {
                    clip.getItemAt(i).uri?.let { uris.add(it) }
                }
            } else if (data?.data != null) {
                uris.add(data.data!!)
            } else if (cameraOutputUri != null) {
                uris.add(cameraOutputUri!!)
            }
            cb.onReceiveValue(if (uris.isNotEmpty()) uris.toTypedArray() else null)
        } else {
            cb.onReceiveValue(null)
        }
        cameraOutputUri = null
    }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

        webView = findViewById(R.id.webView)
        webView.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            databaseEnabled = true
            allowFileAccess = true
            cacheMode = WebSettings.LOAD_DEFAULT
        }

        webView.addJavascriptInterface(AndroidBridge(), "AndroidBridge")

        webView.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                val url = request?.url?.toString() ?: return false
                val baseHost = Uri.parse(PrefsStore.getServerUrl(this@MainActivity)).host
                val targetHost = request.url?.host
                if (targetHost != null && baseHost != null && targetHost == baseHost) {
                    if (request.url?.path?.startsWith("/download/") == true) {
                        startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
                        return true
                    }
                    return false
                }
                // External links (such as GitHub releases) open outside WebView
                startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
                return true
            }
        }

        webView.webChromeClient = object : WebChromeClient() {
            override fun onShowFileChooser(
                webView: WebView?,
                filePathCallback: ValueCallback<Array<Uri>>?,
                fileChooserParams: FileChooserParams?
            ): Boolean {
                fileUploadCallback?.onReceiveValue(null)
                fileUploadCallback = filePathCallback

                val galleryIntent = Intent(Intent.ACTION_GET_CONTENT).apply {
                    addCategory(Intent.CATEGORY_OPENABLE)
                    type = "image/*"
                }
                val cameraIntent = Intent(MediaStore.ACTION_IMAGE_CAPTURE).also { cam ->
                    val tmpFile = File(cacheDir, "receipt_${System.currentTimeMillis()}.jpg")
                    cameraOutputUri = FileProvider.getUriForFile(
                        this@MainActivity,
                        "${BuildConfig.APPLICATION_ID}.fileprovider",
                        tmpFile
                    )
                    cam.putExtra(MediaStore.EXTRA_OUTPUT, cameraOutputUri)
                    cam.addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
                }

                val chooser = Intent(Intent.ACTION_CHOOSER).apply {
                    putExtra(Intent.EXTRA_INTENT, galleryIntent)
                    putExtra(Intent.EXTRA_TITLE, "Scan Receipt")
                    putExtra(Intent.EXTRA_INITIAL_INTENTS, arrayOf(cameraIntent))
                }
                fileChooserLauncher.launch(chooser)
                return true
            }
        }

        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (webView.canGoBack()) webView.goBack() else finish()
            }
        })

        loadTargetUrl(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        if (intent.getBooleanExtra("open_scan", false)) {
            webView.evaluateJavascript("document.getElementById('receiptFileInput')?.click()", null)
        }
    }

    override fun onResume() {
        super.onResume()
        triggerBackgroundSync()
    }

    private fun loadTargetUrl(intent: Intent?) {
        val base = PrefsStore.getServerUrl(this)
        val openScan = intent?.getBooleanExtra("open_scan", false) == true
        val url = if (openScan) "$base/?open_scan=1" else base
        webView.loadUrl(url)
    }

    private fun triggerBackgroundSync() {
        if (PrefsStore.getPendingCount(this) <= 0) return
        val appCtx = applicationContext
        Thread {
            val ok = SyncWorker.flushQueueNow(appCtx)
            if (ok) {
                runOnUiThread {
                    webView.evaluateJavascript("window.onNativeWidgetSynced && window.onNativeWidgetSynced()", null)
                }
            } else {
                SyncWorker.enqueueOneTimeSync(appCtx)
            }
        }.start()
    }

    inner class AndroidBridge {
        @JavascriptInterface
        fun isAndroidApp(): Boolean = true

        @JavascriptInterface
        fun syncAuth(
            token: String,
            cycleId: Long,
            currency: String,
            serverUrl: String,
            cardCashEnabled: Boolean,
            language: String
        ) {
            PrefsStore.syncAuth(
                this@MainActivity,
                token ?: "",
                cycleId,
                currency ?: "USD",
                serverUrl ?: "",
                cardCashEnabled,
                language ?: "en"
            )
            QuickLogWidgetProvider.updateAllWidgets(this@MainActivity)
            triggerBackgroundSync()
        }

        @JavascriptInterface
        fun clearAuth() {
            PrefsStore.clearAuth(this@MainActivity)
            QuickLogWidgetProvider.updateAllWidgets(this@MainActivity)
        }

        @JavascriptInterface
        fun getPendingWidgetTransactions(): String {
            return PrefsStore.getQueueJson(this@MainActivity)
        }

        @JavascriptInterface
        fun triggerWidgetSync() {
            triggerBackgroundSync()
        }
    }
}
