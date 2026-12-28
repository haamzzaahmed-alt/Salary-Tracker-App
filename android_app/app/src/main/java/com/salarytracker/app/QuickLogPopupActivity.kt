package com.salarytracker.app

import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.Bundle
import android.text.Editable
import android.text.TextWatcher
import android.view.View
import android.view.ViewGroup
import android.view.inputmethod.EditorInfo
import android.widget.ArrayAdapter
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.Spinner
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

class QuickLogPopupActivity : AppCompatActivity() {

    private var selectedMethod = "card"
    private lateinit var btnCard: TextView
    private lateinit var btnCash: TextView
    private lateinit var etAmount: EditText
    private lateinit var etNote: EditText
    private lateinit var autoBadge: TextView
    private lateinit var catSpinner: Spinner

    private val catLabels = listOf(
        "✨ Auto-detect Category",
        "🍔 Food & Groceries",
        "🚗 Transportation",
        "🛍️ Shopping",
        "💡 Utilities & Bills",
        "🏥 Health & Medical",
        "🎮 Entertainment",
        "📦 Other"
    )
    private val catValues = listOf(
        "auto",
        "Food & Groceries",
        "Transportation",
        "Shopping",
        "Utilities & Bills",
        "Health & Medical",
        "Entertainment",
        "Other"
    )

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_quick_log_popup)
        window.setLayout(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)

        findViewById<View>(R.id.popupBackdrop).setOnClickListener { finish() }
        findViewById<View>(R.id.popupCloseBtn).setOnClickListener { finish() }

        val scanBtn = findViewById<View>(R.id.popupScanBtn)
        scanBtn.setOnClickListener {
            val intent = Intent(this, MainActivity::class.java)
                .putExtra("open_scan", true)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
            startActivity(intent)
            finish()
        }

        val token = PrefsStore.getToken(this)
        val loginBox = findViewById<LinearLayout>(R.id.popupNeedsLoginBox)
        val formBox = findViewById<LinearLayout>(R.id.popupFormContainer)
        if (token.isBlank()) {
            loginBox.visibility = View.VISIBLE
            formBox.visibility = View.GONE
            findViewById<View>(R.id.popupOpenLoginBtn).setOnClickListener {
                startActivity(Intent(this, MainActivity::class.java))
                finish()
            }
            return
        }

        loginBox.visibility = View.GONE
        formBox.visibility = View.VISIBLE

        val methodRow = findViewById<LinearLayout>(R.id.popupMethodRow)
        methodRow.visibility = if (PrefsStore.isCardCashEnabled(this)) View.VISIBLE else View.GONE

        selectedMethod = intent.getStringExtra("payment_method")?.takeIf { it == "card" || it == "cash" }
            ?: PrefsStore.getLastPaymentMethod(this)

        btnCard = findViewById(R.id.popupBtnCard)
        btnCash = findViewById(R.id.popupBtnCash)
        etAmount = findViewById(R.id.popupEtAmount)
        etNote = findViewById(R.id.popupEtNote)
        autoBadge = findViewById(R.id.popupAutoBadge)
        catSpinner = findViewById(R.id.popupCatSpinner)

        applyMethodUI()
        btnCard.setOnClickListener { selectedMethod = "card"; applyMethodUI() }
        btnCash.setOnClickListener { selectedMethod = "cash"; applyMethodUI() }

        val adapter = object : ArrayAdapter<String>(this, android.R.layout.simple_spinner_item, catLabels) {
            override fun getView(position: Int, convertView: View?, parent: ViewGroup): View {
                val v = super.getView(position, convertView, parent) as TextView
                v.setTextColor(Color.WHITE)
                v.textSize = 13f
                return v
            }

            override fun getDropDownView(position: Int, convertView: View?, parent: ViewGroup): View {
                val v = super.getDropDownView(position, convertView, parent) as TextView
                v.setTextColor(Color.WHITE)
                v.setBackgroundColor(Color.parseColor("#17181D"))
                v.setPadding(32, 24, 32, 24)
                return v
            }
        }
        adapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item)
        catSpinner.adapter = adapter

        etNote.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {}
            override fun afterTextChanged(s: Editable?) {
                val txt = s?.toString()?.trim() ?: ""
                if (txt.isEmpty()) {
                    autoBadge.text = "Auto-category ready"
                } else {
                    val detected = CategoryDetector.detect(txt)
                    autoBadge.text = "Auto: ${CategoryDetector.emoji(detected)} $detected"
                }
            }
        })

        etNote.setOnEditorActionListener { _, actionId, _ ->
            if (actionId == EditorInfo.IME_ACTION_DONE) {
                saveExpense()
                true
            } else false
        }

        findViewById<View>(R.id.popupBtnSave).setOnClickListener { saveExpense() }
        etAmount.requestFocus()
    }

    private fun applyMethodUI() {
        if (selectedMethod == "cash") {
            btnCard.setBackgroundResource(R.drawable.widget_chip_unselected_bg)
            btnCard.setTextColor(Color.parseColor("#8B8F99"))
            btnCash.setBackgroundResource(R.drawable.widget_chip_cash_bg)
            btnCash.setTextColor(Color.parseColor("#22C55E"))
        } else {
            btnCard.setBackgroundResource(R.drawable.widget_chip_card_bg)
            btnCard.setTextColor(Color.parseColor("#FBBF24"))
            btnCash.setBackgroundResource(R.drawable.widget_chip_unselected_bg)
            btnCash.setTextColor(Color.parseColor("#8B8F99"))
        }
    }

    private fun isNetworkConnected(): Boolean {
        val cm = getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
        val net = cm.activeNetwork ?: return false
        val caps = cm.getNetworkCapabilities(net) ?: return false
        return caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
    }

    private fun saveExpense() {
        val rawAmt = etAmount.text.toString().trim()
        val amount = rawAmt.toDoubleOrNull()
        if (amount == null || amount <= 0.0) {
            etAmount.requestFocus()
            Toast.makeText(this, "Enter an amount", Toast.LENGTH_SHORT).show()
            return
        }

        val note = etNote.text.toString().trim()
        val idx = catSpinner.selectedItemPosition.coerceIn(0, catValues.lastIndex)
        val rawCat = catValues[idx]
        val finalCat = if (rawCat == "auto") CategoryDetector.detect(note) else rawCat
        val curr = PrefsStore.getCurrency(this)
        val nowStr = SimpleDateFormat("yyyy-MM-dd HH:mm", Locale.US).format(Date())

        val item = JSONObject().apply {
            put("tempId", "wtmp_${System.currentTimeMillis()}")
            put("cycle_id", PrefsStore.getCycleId(this@QuickLogPopupActivity))
            put("type", "expense")
            put("amount", amount)
            put("note", if (note.isNotEmpty()) note else "Expense")
            put("category", finalCat)
            put("payment_method", selectedMethod)
            put("timestamp", nowStr)
        }

        // Store on phone immediately, update widget, and schedule/trigger background DB sync
        PrefsStore.enqueueTx(this, item)
        PrefsStore.setLastPaymentMethod(this, selectedMethod)
        QuickLogWidgetProvider.updateAllWidgets(this)

        val online = isNetworkConnected()
        val tag = if (selectedMethod == "cash") "💵" else "💳"
        val amtText = if (amount % 1.0 == 0.0) amount.toInt().toString() else amount.toString()
        Toast.makeText(
            this,
            if (online) "$tag -$amtText $curr saved ✓"
            else "$tag -$amtText $curr saved on phone ● Syncs when online",
            Toast.LENGTH_SHORT
        ).show()

        val appCtx = applicationContext
        if (online) {
            Thread {
                val ok = SyncWorker.flushQueueNow(appCtx)
                if (!ok) SyncWorker.enqueueOneTimeSync(appCtx)
            }.start()
        } else {
            SyncWorker.enqueueOneTimeSync(appCtx)
        }

        finish()
    }
}
