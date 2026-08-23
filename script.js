let userBalance = 0;
let freeSpins = 0;
let currentUser = null;

// الأكواد المتاحة للخصم (يمكن للأدمن إضافتها)
let createdCodes = {
    "AUREX2026": 5 // يعطي 5 ضربات مجانية
};

function loginUser() {
    const username = prompt("أدخل اسم المستخدم الخاص بك:");

    if (username) {
        currentUser = username;
        
        // التحقق من حساب الأدمن الخاص بك فقط
        if (username === "abode001006") {
            alert("مرحباً بك يا مدير الموقع الملكي (AUREX).");
            document.getElementById("admin-btn").classList.remove("hidden");
            userBalance = 1000000; // رصيد افتراضي للأدمن بالليرة السورية
        } else {
            alert(`مرحباً بك ${username} في كازينو AUREX!`);
            userBalance = 50000; // رصيد ترحيبي مبدئي 50,000 SY
            document.getElementById("admin-btn").classList.add("hidden");
        }

        updateUI();
    }
}

function updateUI() {
    document.getElementById("balance-display").innerText = `${userBalance.toLocaleString()} SY`;
    document.getElementById("login-btn").innerText = currentUser ? `الحساب: ${currentUser}` : "تسجيل الدخول";
    document.getElementById("spins-count").innerText = freeSpins;
}

function switchTab(tabName) {
    if (tabName === 'sports') return;

    document.querySelectorAll('.tab-content').forEach(tab => tab.classList.add('hidden'));
    document.querySelectorAll('.nav-card').forEach(btn => btn.classList.remove('active'));

    document.getElementById(`tab-${tabName}`).classList.remove('hidden');
    event.currentTarget.classList.add('active');
}

function spinWheel() {
    if (freeSpins > 0) {
        freeSpins--;
        const winAmount = Math.floor(Math.random() * 50000) + 5000;
        userBalance += winAmount;
        alert(`🎉 فزت بـ ${winAmount.toLocaleString()} SY في عجلة الحظ!`);
        updateUI();
    } else {
        alert("ليس لديك ضربات مجانية! قم بإدخال كود سكراتش للحصول عليها.");
    }
}

function redeemScratchCode() {
    const codeInput = document.getElementById("scratch-input").value.trim();

    if (createdCodes[codeInput]) {
        const addedSpins = createdCodes[codeInput];
        freeSpins += addedSpins;
        delete createdCodes[codeInput]; // إلغاء استخدام الكود
        document.getElementById("scratch-input").value = "";
        alert(`✅ تم تفعيل الكود بنجاح! حصلت على ${addedSpins} ضربات مجانية.`);
        updateUI();
    } else {
        alert("❌ الكود غير صحيح أو تم استخدامه من قبل!");
    }
}

function toggleAdminPanel() {
    const adminPanel = document.getElementById("admin-panel");
    adminPanel.classList.toggle("hidden");
    renderAdminCodes();
}

function generateScratchCode() {
    const codeName = document.getElementById("new-code-name").value.trim();
    const spinsCount = parseInt(document.getElementById("new-code-spins").value);

    if (codeName && spinsCount > 0) {
        createdCodes[codeName] = spinsCount;
        alert(`تم إنشاء الكود (${codeName}) بـ ${spinsCount} ضربات مجانية بنجاح!`);
        document.getElementById("new-code-name").value = "";
        document.getElementById("new-code-spins").value = "";
        renderAdminCodes();
    } else {
        alert("يرجى ملء البيانات بشكل صحيح!");
    }
}

function renderAdminCodes() {
    const list = document.getElementById("active-codes-list");
    list.innerHTML = "";
    for (let code in createdCodes) {
        list.innerHTML += `<li><b>${code}</b> : ${createdCodes[code]} ضربات مجانية</li>`;
    }
}
