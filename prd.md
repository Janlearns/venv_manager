# Project: Venv Manager — Windows Virtual Environment Guardian

## 1. Project Overview

Buat aplikasi desktop bernama **Venv Manager**, sebuah utility khusus Windows untuk mendeteksi, memantau, mengelola, dan membersihkan Python Virtual Environments (venv) yang sudah tidak digunakan.

Aplikasi harus berjalan secara otomatis di background ketika Windows dinyalakan melalui Windows Startup.

Aplikasi tidak boleh menghapus virtual environment secara otomatis tanpa persetujuan pengguna.

## 2. Technology Stack

Gunakan:

- Python 3.11+
- PySide6 untuk GUI dan System Tray.
- psutil untuk monitoring proses.
- watchdog untuk monitoring filesystem.
- SQLite untuk menyimpan registry virtual environment.
- Windows Toast Notification untuk notifikasi.
- PyInstaller untuk packaging menjadi executable.
- Windows Startup Registry atau Startup Folder untuk auto-start.

## 3. Core Features

### A. Automatic Startup

Aplikasi harus:

- Otomatis berjalan ketika Windows startup.
- Berjalan di background tanpa membuka jendela utama.
- Menampilkan icon di Windows System Tray.
- Memiliki opsi Enable/Disable Start with Windows.
- Tidak membuka banyak instance aplikasi.
- Tetap berjalan meskipun VS Code atau terminal ditutup.

Gunakan Windows Startup Folder atau Registry Run Key dengan mekanisme yang aman dan dapat dinonaktifkan pengguna.

### B. Virtual Environment Detection

Lakukan scanning pada seluruh fixed drives yang tersedia:

- C:
- D:
- E:
- Drive lainnya.

Identifikasi Python virtual environment berdasarkan keberadaan file `pyvenv.cfg`.

Jangan melakukan scanning terhadap:
- Windows system directories.
- Recycle Bin.
- System Volume Information.
- Folder WindowsApps.
- Folder yang tidak memiliki izin akses.

Hindari scanning folder yang sama berulang kali dan gunakan background thread agar tidak mengganggu performa komputer.

### C. Environment Registry

Simpan metadata menggunakan SQLite.

Informasi yang disimpan:
- Environment ID.
- Environment path.
- Python version.
- Creation date jika tersedia.
- Last detected activity.
- Last active timestamp.
- Total disk usage.
- Environment status.
- Project directory jika dapat diidentifikasi.

Jangan menyimpan atau mengubah isi package maupun konfigurasi environment.

### D. Process Monitoring

Gunakan psutil untuk mendeteksi proses Python yang menggunakan virtual environment.

Identifikasi executable melalui:
- python.exe
- pythonw.exe
- Python process yang executable path-nya berada di dalam venv.

Lakukan pemeriksaan berkala.

Jangan menganggap environment tidak terpakai hanya karena VS Code ditutup.

Perhatikan juga:
- Jupyter Kernel.
- Python background process.
- Python services.
- Scheduled tasks.
- Proses lain yang masih menggunakan environment.

Jika status penggunaan tidak dapat dipastikan, tandai sebagai UNKNOWN, bukan UNUSED.

### E. Inactive Environment Detection

Ketika sebuah environment yang sebelumnya terdeteksi aktif sudah tidak memiliki proses Python yang menggunakannya:

1. Tunggu periode grace period.
2. Lakukan pemeriksaan ulang.
3. Pastikan tidak ada proses baru yang menggunakan environment.
4. Tampilkan Windows notification.
5. Minta konfirmasi pengguna.

Jangan langsung menghapus environment.

Tambahkan konfigurasi grace period yang dapat diubah pengguna.

### F. Windows Notification

Contoh notifikasi:

Title:
Virtual Environment Inactive

Message:
Environment tidak lagi terdeteksi digunakan.

Path:
D:\Projects\myproject\venv

Actions:
- Review Environment
- Delete Environment
- Keep Environment

Pastikan tombol notifikasi benar-benar menjalankan tindakan yang sesuai.

### G. Safe Deletion

Sebelum menghapus environment:

1. Pastikan path valid.
2. Pastikan folder mengandung pyvenv.cfg.
3. Pastikan folder bukan root drive.
4. Pastikan tidak ada proses yang menggunakannya.
5. Tampilkan konfirmasi final.
6. Tampilkan estimasi ukuran folder yang akan dihapus.
7. Hapus hanya folder virtual environment yang dipilih.
8. Update SQLite registry.
9. Catat aktivitas penghapusan.

Jangan pernah menghapus folder project induk.

Jangan pernah melakukan recursive deletion terhadap path yang tidak tervalidasi.

### H. Storage Analyzer

Tampilkan:
- Total virtual environments.
- Active environments.
- Inactive environments.
- Total storage consumed.
- Potentially recoverable storage.
- Environment dengan ukuran terbesar.

## 4. GUI Design

Buat interface modern dengan PySide6.

Gunakan dark mode sebagai default.

Dashboard harus memiliki:

1. Overview
2. All Environments
3. Active Environments
4. Inactive Environments
5. Storage Analyzer
6. Activity History
7. Settings

Setiap environment harus menampilkan:
- Nama folder.
- Full path.
- Python version.
- Storage usage.
- Last activity.
- Current status.

Tambahkan search dan filter.

## 5. System Tray

Aplikasi harus memiliki menu:

- Open Dashboard.
- Scan All Drives.
- Active Environments.
- Inactive Environments.
- Settings.
- Start with Windows.
- Exit.

Ketika dashboard ditutup, aplikasi tetap berjalan di system tray.

Hanya menu Exit yang benar-benar menghentikan aplikasi.

## 6. Project Architecture

Gunakan arsitektur modular dan OOP.

Contoh struktur:

venv_manager/
- main.py
- app/
  - core/
    - scanner.py
    - process_monitor.py
    - environment_registry.py
    - environment_analyzer.py
    - safe_deletion.py
    - startup_manager.py
  - database/
    - models.py
    - repository.py
    - database.py
  - notifications/
    - windows_notification.py
  - ui/
    - dashboard.py
    - system_tray.py
    - environment_view.py
    - settings.py
  - utils/
    - path_validator.py
    - storage_calculator.py
- tests/
- requirements.txt
- README.md

## 7. Performance Requirements

- Gunakan asynchronous/background workers untuk scanning.
- Jangan memblokir GUI thread.
- Hindari scanning seluruh drive terlalu sering.
- Gunakan incremental scanning.
- Hindari duplicate process monitoring.
- Gunakan logging dan error handling.
- Aplikasi harus ringan ketika idle.

## 8. Security Requirements

- Jangan pernah menghapus environment tanpa persetujuan.
- Jangan menjalankan aplikasi dengan administrator privilege secara default.
- Validasi seluruh path sebelum operasi filesystem.
- Jangan mengikuti symbolic links saat melakukan recursive deletion.
- Jangan menghapus folder yang sedang digunakan.
- Simpan database di direktori AppData pengguna.
- Berikan opsi backup registry database.
- Catat semua aktivitas deletion.

## 9. Development Stages

Bangun aplikasi secara bertahap:

Phase 1:
Implementasikan environment scanner dan SQLite registry.

Phase 2:
Implementasikan process monitoring dan inactive detection.

Phase 3:
Implementasikan Windows Toast Notification.

Phase 4:
Implementasikan PySide6 dashboard dan System Tray.

Phase 5:
Implementasikan Windows Startup Manager.

Phase 6:
Implementasikan Safe Deletion dan Storage Analyzer.

Phase 7:
Testing, bug fixing, dan packaging menggunakan PyInstaller.

## 10. Expected Output

Hasil akhir harus berupa aplikasi Windows yang:

- Bisa dijalankan sebagai `.exe`.
- Otomatis aktif saat Windows startup.
- Berjalan di background melalui System Tray.
- Bisa mendeteksi virtual environments di semua fixed drives.
- Bisa memantau penggunaan environment.
- Bisa memberikan notifikasi ketika environment tidak lagi terdeteksi aktif.
- Meminta persetujuan sebelum menghapus environment.
- Memiliki dashboard untuk mengelola seluruh environment.

Jangan hanya membuat prototype UI.

Implementasikan fungsi yang benar-benar bekerja.

Mulai dari Phase 1, buat kode yang modular, berikan penjelasan setiap modul, implementasikan unit test, dan pastikan setiap fase dapat dijalankan sebelum melanjutkan ke fase berikutnya.