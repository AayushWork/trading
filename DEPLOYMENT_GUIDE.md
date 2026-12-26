# 🚀 Zerodha Algo Trading Lab — Standalone Setup & Deployment Guide

This guide walks you through setting up and running the **Zerodha Algo Trading System & Research Lab** on any computer (Mac or Windows) without requiring any AI tools or external dependencies.

---

## 📋 System Prerequisites

| Requirement | Details |
| :--- | :--- |
| **Operating System** | macOS (Intel / Apple Silicon M1/M2/M3/M4) or Windows (10 / 11) |
| **Python** | **Python 3.9, 3.10, 3.11, or 3.12** ([Download from python.org](https://www.python.org/downloads/)) |
| **Git** | Optional (to clone repo) or just copy the project folder directly |
| **Browser** | Chrome, Edge, Safari, or Brave |
| **Zerodha Account** | Kite Connect API Key & Secret ([developers.kite.trade](https://developers.kite.trade/)) |

---

## 🍏 Part 1: Setup on macOS (Apple Silicon / Intel)

### Step 1: Install Python (If Not Already Installed)
1. Open **Terminal** (`Cmd + Space` $\to$ type `Terminal`).
2. Check if Python 3 is installed:
   ```bash
   python3 --version
   ```
   *If not installed, install via Homebrew (`brew install python@3.11`) or download the macOS installer from [python.org](https://www.python.org/downloads/macos/).*

### Step 2: Navigate to Project Directory
```bash
cd /path/to/your/project-folder
```

### Step 3: Create & Activate Virtual Environment
```bash
python3 -m venv .venv
source .venv/bin/activate
```
*(Your terminal prompt will now show `(.venv)`).*

### Step 4: Install Dependencies
```bash
pip install --upgrade pip
pip install -r requirements.txt
```

### Step 5: Configure `.env` File
Create a file named `.env` in the root folder (or edit existing):
```env
KITE_API_KEY=your_zerodha_api_key
KITE_API_SECRET=your_zerodha_api_secret
TRADING_MODE=paper
```
Register `http://127.0.0.1:5000/callback` as the redirect URL in the Kite developer console (the app listens on port 5000 for the login redirect).
Capital, slots and risk limits are set in `config/settings.yaml` or in the dashboard's "Capital Sizing" section; they are not read from `.env`.

### Step 6: Launch the App
```bash
python3 start_dashboard.py
```
Open **`http://localhost:8500`** in your browser.

---

## 🪟 Part 2: Setup on Windows (Windows 10 / 11)

### Step 1: Install Python
1. Download Python 3.11 or 3.12 from [python.org](https://www.python.org/downloads/windows/).
2. ⚠️ **IMPORTANT during installation**: Check the box that says **`☑ Add python.exe to PATH`** before clicking "Install Now".
3. Open **Command Prompt** (`cmd`) or **PowerShell** and verify:
   ```cmd
   python --version
   ```

### Step 2: Navigate to Project Directory
```cmd
cd C:\path\to\your\project-folder
```

### Step 3: Create & Activate Virtual Environment
* **In Command Prompt (`cmd`)**:
  ```cmd
  python -m venv .venv
  .venv\Scripts\activate.bat
  ```
* **In PowerShell**:
  ```powershell
  python -m venv .venv
  .\.venv\Scripts\Activate.ps1
  ```
  *(If PowerShell shows a script execution error, run `Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser` once).*

### Step 4: Install Dependencies
```cmd
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### Step 5: Configure `.env` File
Create a `.env` file in the project folder with:
```env
KITE_API_KEY=your_zerodha_api_key
KITE_API_SECRET=your_zerodha_api_secret
TRADING_MODE=paper
```
Register `http://127.0.0.1:5000/callback` as the redirect URL in the Kite developer console (the app listens on port 5000 for the login redirect).
Capital, slots and risk limits are set in `config/settings.yaml` or in the dashboard's "Capital Sizing" section; they are not read from `.env`.

### Step 6: Launch the App
```cmd
python start_dashboard.py
```
Open **`http://localhost:8500`** in your browser.

---

## 🌅 Daily Morning Trading Workflow

```mermaid
sequenceDiagram
    autonumber
    actor You as You
    participant Dashboard as Web Dashboard (Port 8500)
    participant Zerodha as Official Zerodha Kite Portal
    participant Bot as Autonomous Execution Engine
    
    You->>Dashboard: Open http://localhost:8500 at 9:05 AM
    You->>Dashboard: Click "1-Click Login to Zerodha Kite"
    Dashboard->>Zerodha: Opens official login window
    You->>Zerodha: Enter Password & Phone OTP securely
    Zerodha-->>Dashboard: Daily session cached in .token_cache.json
    You->>Dashboard: Run the watchlist scan and approve buys at 9:20 AM
    Dashboard->>Bot: Scans the basket, deploys up to 3 slots, attaches Cloud GTT Stop-Losses
    You-->>Dashboard: Close tab / go about your day!
```

1. **9:05 AM — Authenticate for Today**:
   - Open the **"⚡ Zerodha Trading Terminal"** tab.
   - Click the orange **`🔗 1-Click Login to Zerodha Kite (Official Portal)`** button.
   - Enter your Zerodha password & mobile OTP on Zerodha's official site.
   - You will see: *"✅ Zerodha Kite Authentication Successful!"*.
2. **9:20 AM — Scan & Execute**:
   - Choose **`Paper Simulation`** (practice) or **`Live Kite Connect`** (real capital).
   - Click **`🔍 Run Watchlist Scan`**, review the sized orders, then approve with **`⚡ 1-Click Buy`** (or buy a single setup).
   - The scan covers the selected basket (default: the Nifty 500 list), ranks signals by 63-day return, sizes up to 3 positions (~₹33,333 each on ₹1 Lakh), places CNC buy orders, and attaches **GTT Stop-Losses directly on Zerodha cloud servers**.
3. **Close the Browser**:
   - Zerodha's exchange servers hold your stop-loss. If price drops, Zerodha executes the exit and sends an SMS/notification to your phone.

---

## 🛠️ Helpful Commands

| Action | Command (Mac / Linux) | Command (Windows) |
| :--- | :--- | :--- |
| **Start on Default Port (8500)** | `python3 start_dashboard.py` | `python start_dashboard.py` |
| **Start on Custom Port (e.g. 8501)** | `python3 start_dashboard.py 8501` | `python start_dashboard.py 8501` |
| **Run Unit Test Suite** | `pytest` | `pytest` |
| **Clean Up Stale Dashboard Processes** | `python3 -c "from src.utils.port_cleaner import cleanup_ports; cleanup_ports()"` | `python -c "from src.utils.port_cleaner import cleanup_ports; cleanup_ports()"` |

---

## ❓ Frequently Asked Questions (FAQ)

### 1. Does my computer need to stay on all day?
**No.** Breakout swing trades develop over 2–8 weeks. Stop-loss orders are stored on **Zerodha's cloud exchange servers (GTT)**. Even if your computer is powered off or disconnected from the internet, Zerodha will trigger your stop-loss automatically.

### 2. Do I need a Static IP?
**No.** Zerodha allows the Static IP field in the Developer Console to be left completely blank. The bot works across Home Wi-Fi, Office Wi-Fi, and Mobile Hotspots seamlessly.

### 3. How do I switch from Paper Trading to Real Money?
In the **"⚡ Zerodha Trading Terminal"** tab, toggle the radio button from **`Paper Simulation`** to **`Live Kite Connect (Real NSE Orders)`**.
