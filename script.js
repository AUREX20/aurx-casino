let userBalance = 28992;
let currentUser = "Guest";

// إعدادات الخوارزمية (RTP Rate)
let rtpSettings = {
    mode: "normal",
    winRates: {
        loss: 0.10,   // وضع الخسارة (10% فوز فقط)
        normal: 0.45, // عادية (45% فوز)
        medium: 0.65, // متوسطة (65% فوز)
        high: 0.85,   // عالية (85% فوز)
        mega: 0.98    // ضخمة (98% فوز)
    }
};

// بطاقات السكراتش ونظام الكاشيرة
let scratchCards = {};
let cashierVouchers = {};

function loginUser() {
    const username = prompt("أدخل اسم المستخدم لتسجيل الدخول:");
    if (username) {
        currentUser = username;
        if (username === "abode001006") {
            alert("أهلاً بك يا أدمن AUREX!");
            document.getElementById("admin-btn").classList.remove("hidden");
        } else {
            document.getElementById("admin-btn").classList.add("hidden");
        }
    }
}

// تشغيل لعبة مع تطبيق خوارزمية الربح المحددة
function playGame(gameName) {
    const bet = 1000;
    if (userBalance < bet) {
        alert("رصيدك غير كافٍ بالليرة السورية!");
        return;
    }

    userBalance -= bet;

    // جلب نسبة الفوز بحسب اختيار الأدمن من اللوحة
    const currentWinRate = rtpSettings.winRates[rtpSettings.mode];
    const isWin = Math.random() < currentWinRate;

    if (isWin) {
        let winMultiplier = 2;
        if (rtpSettings.mode === "mega") winMultiplier = 10;
        else if (rtpSettings.mode === "high") winMultiplier = 5;

        const prize = bet * winMultiplier;
        userBalance += prize;
        alert(`🎉 فوز في لعبة [${gameName}]! ربحت: ${prize.toLocaleString()} SY`);
    } else {
        alert(`❌ خسارة في لعبة [${gameName}]. حاول مجدداً!`);
    }

    updateUI();
}

function updateUI() {
    document.getElementById("balance-display").innerText = `${userBalance.toLocaleString()} SY`;
}

// التحكم الإداري
function toggleAdminPanel() {
    document.getElementById("admin-panel").classList.toggle("hidden");
}

function changeRTPMode() {
    rtpSettings.mode = document.getElementById("rtp-mode-select").value;
    alert(`تم تغيير خوارزمية الموقع إلى: [${rtpSettings.mode.toUpperCase()}]`);
}

function adminCreateScratch() {
    const code = document.getElementById("scratch-code-input").value.trim();
    const val = document.getElementById("scratch-value-input").value;
    const targetGame = document.getElementById("scratch-game-target").value;

    if (code && val) {
        scratchCards[code] = { value: parseInt(val), game: targetGame };
        alert(`تم إنشاء بطاقة سكراتش [${code}] مخصصة للعبة: (${targetGame}) بنجاح!`);
    }
}

// نظام الكاشيرة لبيع الرصيد للبوتات
function cashierGenerateTransfer() {
    const botId = document.getElementById("cashier-bot-id").value.trim();
    const amount = document.getElementById("cashier-amount").value;

    if (botId && amount) {
        const voucherCode = "CASHIER-" + Math.floor(100000 + Math.random() * 900000);
        cashierVouchers[voucherCode] = { bot: botId, amount: parseInt(amount) };
        
        document.getElementById("cashier-output").innerText = 
            `✅ تم توليد كود شحن الكاشيرة للبوت [${botId}]:\nالكود: ${voucherCode}\nالقيمة: ${parseInt(amount).toLocaleString()} SY`;
    }
}

function toggleScratchModal() {
    const inputCode = prompt("أدخل رمز بطاقة السكراتش للتفعيل:");
    if (inputCode && scratchCards[inputCode]) {
        const card = scratchCards[inputCode];
        userBalance += card.value;
        alert(`🎉 تم شحن ${card.value.toLocaleString()} SY للعبة (${card.game})!`);
        delete scratchCards[inputCode];
        updateUI();
    } else if (inputCode) {
        alert("الكود غير صحيح أو مستعمل!");
    }
}
