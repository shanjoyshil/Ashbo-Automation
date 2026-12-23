# Credit Limit Processing System

## Files

| Module | Purpose |
|--------|---------|
| `outlook_reader.py` | Outlook COM integration for reading emails |
| `number_extractor.py` | MSISDN extraction with context filtering |
| `excel_handler.py` | Excel export with file lock detection |
| `cross_matcher.py` | Set-based reconciliation |
| `main.py` | CLI workflow orchestration |
| `app.py` | Streamlit dashboard (Outlook & Manual modes) |
| `background_service.py` | Windows background service |

## Quick Start

### CLI Mode
```powershell
py main.py
```

### Streamlit Dashboard
```powershell
streamlit run app.py
```

### Background Service (Single Check)
```powershell
py background_service.py --once
```

### Background Service (Continuous)
```powershell
py background_service.py --interval 30
```

## Production Server (Office LAN)

### Start the production server

```powershell
py run_server.py
```

Or specify a custom port:

```powershell
py run_server.py --port 8080
```

Or use the `PORT` environment variable:

```powershell
set PORT=8080
py run_server.py
```

### How users access the application

1. Find the Windows server machine's LAN IP address:
   ```powershell
   ipconfig
   ```
   Look for the IPv4 Address under the active network adapter (e.g. `192.168.1.100`).

2. Users open their browser and navigate to:
   ```
   http://192.168.1.100:5000
   ```
   Replace `192.168.1.100` with the actual server IP and `5000` with the configured port.

3. All Credit Limit processing runs on the server machine only.
   Outlook Desktop must be installed and configured on the server.
   Client browsers only see the web UI and download results.

### How to stop the server

Press `Ctrl+C` in the terminal window where `run_server.py` is running.

### Windows Firewall

When starting the server for the first time, Windows may prompt to allow Python
through the firewall on the chosen port. Allow access for Private networks (office LAN).
Do NOT allow access for Public networks.

## Windows Auto-Start Setup

1. Open Task Scheduler
2. Create Basic Task → "Credit Limit Service"
3. Trigger: "When I log on"
4. Action: Start a program
5. Program: `pythonw.exe` (from your Python installation)
6. Arguments: `C:\Users\HP\Desktop\Credit Limit check\background_service.py`
7. Finish

The service will:
- Check for new emails every 30 seconds
- Skip IGNORE_SENDERS (case-insensitive)
- Append to daily Excel file: `credit_limit_YYYY-MM-DD.xlsx`
- Log to `logs/app.log`