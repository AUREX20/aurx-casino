let userBalance = 0;
let isLoggedIn = false;

function loginUser() {
    if (!isLoggedIn) {
        const username = prompt("أدخل اسم المستخدم لتسجيل الدخول:");
        
        if (username) {
            isLoggedIn = true;
            
            // حساب الأدمن
            if (username.toLowerCase() === "admin") {
                alert("تم تسجيل الدخول كـ أدمن! تم منحك رصيد $1000.");
                userBalance = 1000;
                document.getElementById("admin-btn").classList.remove("hidden");
            } else {
                alert(`مرحباً بك ${username}! تم منحك $100 رصيد ترحيبي.`);
                userBalance = 100;
            }

            updateUI(username);
        }
    }
}

function updateUI(username) {
    document.getElementById("balance-display").innerText = `الرصيد: $${userBalance}.00`;
    document.getElementById("login-btn").innerText = `الحساب: ${username}`;
}

function toggleAdminPanel() {
    const adminPanel = document.getElementById("admin-panel");
    adminPanel.classList.toggle("hidden");
}

function addBonusToAdmin() {
    userBalance += 500;
    document.getElementById("balance-display").innerText = `الرصيد: $${userBalance}.00`;
    alert("تم إضافة $500 لرصيدك كـ أدمن!");
}
