# Venv Manager (Windows Virtual Environment Guardian)

Desktop utility khusus Windows untuk mendeteksi, memantau, menganalisis penyimpanan, dan membersihkan Python Virtual Environments (`venv`) secara aman dengan persetujuan eksplisit pengguna.

## Kenapa Dibuat

Saya kesal karena selalu lupa menghapus venv setelah selesai dipakai. Folder-nya tertinggal di mana-mana dan terus memakan disk. Aplikasi ini berjalan di belakang dan bertanya tepat saat venv selesai dipakai: **Hapus** atau **Biarkan**.

![Popup bertanya Hapus atau Biarkan](docs/popup.png)

Presentasi project: [docs/Venv_Manager.pptx](docs/Venv_Manager.pptx)

## Fitur Utama

- **Automatic Startup & Background Guardian**: Berjalan otomatis saat Windows menyala dengan mode `--background` di Windows System Tray tanpa membuka jendela utama. Mendukung `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` (tanpa hak administrator) dengan fallback Startup Folder, serta single-instance guard (`CreateMutexW` + `QLocalServer`) agar tidak membuka banyak instance.
- **Multi-Drive Virtual Environment Scanner**: Memindai semua fixed drive Windows (`C:`, `D:`, `E:`, dll.) berdasarkan keberadaan file `pyvenv.cfg` menggunakan background worker thread (`QThread`). Otomatis melewati folder sistem Windows, `$Recycle.Bin`, `System Volume Information`, `WindowsApps`, `node_modules`, symlink/junction, dan folder tanpa izin akses. Mendukung incremental scan, dan `watchdog` memantau semua fixed drive sehingga venv baru langsung tercatat.
- **SQLite Registry di AppData**: Menyimpan seluruh metadata environment, pengaturan, dan audit log di `%APPDATA%\VenvManager\venv_registry.db` dengan fitur hot backup (`sqlite3.Connection.backup`). Tidak pernah mengubah isi package maupun konfigurasi venv.
- **Process Monitoring & Inactive Detection**: Menggunakan `psutil` untuk mendeteksi `python.exe`, `pythonw.exe`, Jupyter Kernel (`ipykernel`), Python services, worker/scheduled tasks, dan terminal (cmd/PowerShell) dengan venv yang sedang di-`activate`. Tidak menandai environment tidak terpakai hanya karena VS Code ditutup. Environment yang belum dapat dipastikan statusnya ditandai `UNKNOWN`. Environment yang sebelumnya `ACTIVE` harus melewati grace period yang dapat dikonfigurasi dan verifikasi ulang sebelum ditandai `INACTIVE`.
- **Interactive Windows Toast Notification**: Menampilkan notifikasi native Windows (`winsdk`) dengan tombol aksi nyata. Bila notifikasi Windows dimatikan, pertanyaan yang sama muncul di popup aplikasi:
  - **Hapus**: Langsung menghapus folder venv setelah validasi keamanan (ditolak bila venv sedang dipakai lagi).
  - **Biarkan**: Menutup notifikasi. Notifikasi muncul lagi setelah venv dipakai dan ditutup berikutnya.
- **Popup Venv Aktif**: Popup kecil di kanan bawah menampilkan daftar venv yang sedang dipakai setiap kali ada venv mulai digunakan, atau saat ikon tray diklik.
- **Safe Deletion**: Validasi berlapis sebelum penghapusan (path valid, mengandung `pyvenv.cfg`, bukan root drive / folder sistem / symlink, tidak ada proses aktif, konfirmasi checkbox eksplisit, estimasi ukuran folder). Menggunakan penghapusan rekursif khusus tanpa mengikuti symbolic link atau NTFS junction, serta tidak pernah menghapus folder project induk.
- **Storage Analyzer & Modern PySide6 GUI**: Antarmuka dark mode sebagai default (dengan opsi light mode) mencakup 7 halaman navigasi: Overview, All Environments, Active Environments, Inactive Environments, Storage Analyzer, Activity History, dan Settings.

## Arsitektur Modul

```text
venv_manager/
├── main.py                              # Entrypoint aplikasi (--background, --scan-now, single instance)
├── build_exe.py                         # Generator ikon .ico & builder PyInstaller
├── venv_manager.spec                    # Konfigurasi packaging PyInstaller (.exe windowed)
├── requirements.txt                     # Daftar dependensi Python
├── app/
│   ├── config.py                        # Konstanta aplikasi & direktori %APPDATA%\VenvManager
│   ├── logger.py                        # Rotating file & console logging
│   ├── core/
│   │   ├── scanner.py                   # Scanner multi-drive + incremental scan
│   │   ├── process_monitor.py           # Monitoring proses psutil + state machine grace period
│   │   ├── environment_registry.py      # Layanan registry SQLite, settings, rekonsiliasi & backup
│   │   ├── environment_analyzer.py      # Storage Analyzer (total, recoverable, per drive, terbesar)
│   │   ├── safe_deletion.py             # Validasi keamanan & penghapusan rekursif tanpa symlink
│   │   ├── startup_manager.py           # Manajemen Start with Windows (HKCU Run + Startup Folder)
│   │   ├── filesystem_watcher.py        # Observer watchdog pada semua fixed drive
│   │   └── controller.py                # Orkestrator Qt QThread worker, timer, dan sinyal UI
│   ├── database/
│   │   ├── models.py                    # Dataclass model (VirtualEnvironment, ProcessMatch, dll.)
│   │   ├── database.py                  # Manajemen koneksi SQLite WAL & backup
│   │   └── repository.py                # Query CRUD environments, activity_history, settings
│   ├── notifications/
│   │   └── windows_notification.py      # Windows Toast XML, registrasi AUMID HKCU, routing tombol
│   ├── ui/
│   │   ├── dashboard.py                 # Jendela utama 7 halaman & hide-to-tray saat ditutup
│   │   ├── active_popup.py              # Popup kanan bawah daftar venv yang sedang dipakai
│   │   ├── system_tray.py               # Menu System Tray tersinkronisasi live
│   │   ├── environment_view.py          # Tabel environment dengan search, filter, sort & aksi
│   │   ├── storage_view.py              # Visualisasi Storage Analyzer
│   │   ├── history_view.py              # Audit log Activity History
│   │   ├── settings.py                  # Pengaturan startup, grace period, eksklusi, tema & backup
│   │   ├── dialogs.py                   # Dialog konfirmasi Safe Deletion & Environment Detail
│   │   ├── icons.py                     # Renderer ikon vektor & ekspor PNG/ICO
│   │   └── theme.py                     # Stylesheet Dark Mode (default) & Light Mode
│   └── utils/
│       ├── path_validator.py            # Validasi path, deteksi fixed drive, pyvenv.cfg & symlink
│       ├── storage_calculator.py        # Kalkulasi ukuran folder tanpa mengikuti symlink
│       └── single_instance.py           # Lock Windows Named Mutex + QLocalServer IPC
└── tests/
    ├── test_phase1_scanner_registry.py
    ├── test_phase2_process_monitor.py
    ├── test_phase3_notifications.py
    ├── test_phase4_ui_tray.py
    ├── test_phase5_startup_manager.py
    └── test_phase6_safe_deletion_analyzer.py
```

## Menjalankan Aplikasi

```powershell
# Instal dependensi
pip install -r requirements.txt

# Jalankan System Tray + popup venv aktif
python main.py

# Jalankan diam-diam di System Tray (mode Windows Startup)
python main.py --background
```

## Menjalankan Unit Test

```powershell
python -m unittest discover -s tests -v
```

## Packaging menjadi Windows Executable (.exe)

```powershell
python build_exe.py
```

Output executable akan tersedia di `dist\VenvManager.exe`.
