# AutoTab Studio

Aplikasi latihan gitar pribadi: audio → pemisahan instrumen → draf nada/tab → dengarkan dan koreksi. Antarmuka berbahasa Indonesia, dapat dibuka dari komputer atau ponsel ketika server tersedia.

**Status 0.1:** aplikasi berfungsi pada lingkungan uji Linux/Python 3.12. Hasil transkripsi masih draf. Baca [hasil pengujian](VALIDATION.md) untuk membedakan fungsi yang bekerja dengan akurasi musik. Deployment server belum termasuk hasil yang terverifikasi.

## Fitur

- Unggah WAV, MP3, M4A, FLAC, OGG, OPUS, atau video dengan audio; masukkan tautan satu video YouTube jika sumber mengizinkan pengambilan.
- Pilih waktu mulai dan durasi di aplikasi; pengguna tidak perlu membuat potongan rekaman sendiri.
- Pisahkan enam stem dengan Demucs `htdemucs_6s`: gitar, bass, drum, vokal, piano, dan other.
- Basic Pitch/ONNX membaca nada dan kontur pitch. Penyusun fret memperhitungkan tuning, capo, nada bersamaan, sustain, dan jangkauan posisi.
- Estimasi BPM, ketukan, nada dasar, dan chord mayor/minor. Chord memakai CQT-CENS/template sebagai baseline; chord 7, sus, dan bentuk lain dapat ditulis saat koreksi. Batas pergantian chord masih perkiraan.
- Transpose label chord, nada/tab dan audio; setelah label awal benar, `C Am F G` naik dua semitone menjadi `D Bm G A`.
- Putar stem, perlambat tanpa sengaja mengubah pitch, pilih loop A/B, dan bandingkan dengan suara tab sintetis.
- Koreksi nada, posisi, durasi, chord, tempo dan nada dasar; tambahkan teknik secara manual. Koreksi disimpan bersama riwayat dan dapat dibatalkan.
- Ekspor TXT, MIDI dan JSON lengkap beserta analisis asli serta riwayat.

Tidak ada langganan API, kredit, atau kuota lagu harian di aplikasi. Perangkat tetap membutuhkan ruang disk dan waktu CPU. Batas ukuran berkas/durasi adalah pengaturan sumber daya yang dapat diubah pemilik server.

## Batas kemampuan yang terlihat di aplikasi

- Posisi fret merupakan usulan yang bisa dimainkan, bukan bukti posisi asli gitaris.
- Nada kromatis dan timing asli tidak dibuang atau dipaksa masuk satu tangga nada/kisi tempo.
- Nada yang tidak dapat diposisikan tetap ditampilkan sebagai belum memiliki posisi.
- Skor model/template tidak dianggap persentase akurasi.
- Teknik seperti hammer-on, pull-off, slide, slap dan tapping ditandai **manual** pada versi ini. Kontur pitch terdeteksi tidak dianggap bukti teknik tertentu.
- Efek, amp, kabinet, merek dan pengaturan perangkat **belum dikenali otomatis**. Tidak ada hasil atau merek rekaan.
- Koreksi memperbaiki proyek tersebut. Koreksi tidak melatih ulang model secara otomatis.
- MIDI memuat pitch dan timing nada; teknik/posisi/kontur rinci disimpan dalam JSON. Tab TXT memakai timestamp; jarak kolomnya bukan notasi ritme standar.

## Instalasi Linux

Gunakan Python **3.11 atau 3.12**, FFmpeg dan git. Versi penuh diuji pada Linux x86_64 dengan Torch/Torchaudio 2.8 CPU. Tidak memerlukan GPU.

```bash
git clone https://github.com/s4tsur4-prog/AutoTab.git
cd AutoTab
python3 studio/scripts/install.py
bash studio/scripts/run.sh
```

Buka **http://127.0.0.1:8799** pada perangkat yang menjalankan aplikasi.

Pemasang membuat `studio/.venv` dan tidak mengubah paket Python global. Model Demucs diunduh saat pemisahan pertama. Sediakan ruang beberapa GB untuk lingkungan dan audio.

Jika hanya mengolah rekaman gitar yang sudah terpisah:

```bash
python3 studio/scripts/install.py --light
```

Mode ringan tidak memasang Demucs. Antarmuka menonaktifkan opsi pemisahan bila mesin itu tidak tersedia. Mac Intel tidak didukung oleh paket Torch versi penuh ini; mode ringan disediakan, tetapi belum diuji di Mac. Versi penuh disarankan dijalankan di Linux.

### Mengapa Basic Pitch dipasang dengan `--no-deps`?

Studio secara eksplisit memakai model ONNX resmi yang disertakan Basic Pitch. Metadata Basic Pitch 0.4.0 masih menarik TensorFlow lama untuk Linux/Python baru. Pemasang memasang seluruh dependensi inference yang dibutuhkan, lalu Basic Pitch tanpa cabang TensorFlow. Peringatan bahwa CoreML/TFLite/TensorFlow tidak terpasang tidak berarti ONNX gagal; jalankan uji inference untuk memastikannya. `pip check` dapat tetap melaporkan TensorFlow dari metadata upstream.

## Pemakaian

1. Pilih file atau tautan YouTube, lalu tentukan bagian yang ingin dipelajari.
2. Aktifkan pemisahan untuk lagu dengan banyak instrumen. Untuk gitar solo yang sudah bersih, matikan opsi ini.
3. Tunggu analisis. Pemutar mulai dari Audio asli. Pilih stem gitar bila ingin mendengar hasil pemisahannya, perlambat, dan gunakan A/B untuk mengulang frasa.
4. Klik angka tab untuk mengubah nada/posisinya. Label teknik yang dipilih adalah koreksi pengguna.
5. Simpan koreksi, ubah nada dasar bila diperlukan, lalu unduh hasil.

Tombol demo menghasilkan audio latihan sintetis dan benar-benar mengirimkannya melalui mesin analisis. Demo tersebut bukan rekaman lagu pengguna dan bukan pengukuran akurasi lagu.

Jika suara belum terdengar, pilih **Audio asli** dan mulai dari **0:00**. Stem hasil pemisahan dapat sangat pelan, terutama pada audio sintetis yang tidak dikenali sebagai gitar. Bagian **Pemutar bawaan perangkat** membuka kontrol audio browser untuk sumber yang sama. Pesan pemutar membedakan izin pemutaran, masalah jaringan, format/decode, dan kondisi mute atau volume nol; aplikasi tidak mengubah volume perangkat secara otomatis.

Pergantian instrumen di tengah audio mempertahankan posisinya. Setelah audio selesai, sumber berikutnya kembali ke awal dan menunggu tombol Putar.

## Data dan akses

Data default: `~/.local/share/autotab-studio`, terpisah dari checkout Git. Setiap proyek menyimpan sumber, clip, stem, analisis asli dan riwayat koreksi. Pencadangan cukup menyalin direktori data ketika aplikasi berhenti. Audio pengguna, cache model dan token tidak dikirim ke GitHub.

| Variabel | Default / fungsi |
|---|---|
| `STUDIO_DATA_DIR` | Direktori data proyek |
| `STUDIO_ACCESS_TOKEN` | Kunci akses pribadi; wajib untuk bind ke alamat selain loopback |
| `STUDIO_MAX_UPLOAD_MB` | 200 MB per file, dapat diubah |
| `STUDIO_MAX_DURATION` | 900 detik per analisis, dapat diubah |
| `STUDIO_ANALYSIS_THREADS` | 2; gunakan 1 di VPS bersama |
| `STUDIO_YTDLP_SYSTEM_CA` | Set `1` hanya bila jaringan memakai CA tepercaya dari sistem operasi; TLS tetap diverifikasi |

Jalankan **satu worker API** per direktori data. Antrean analisis berjalan satu per satu. Proyek yang terputus karena restart ditandai gagal dengan pesan yang jelas.

Untuk server, tersedia [template systemd](scripts/autotab-studio.service) dengan satu CPU, batas memori 3 GB, user layanan khusus, loopback, dan direktori data terpisah. Siapkan `/etc/autotab-studio.env` dengan token, izin 0600, serta direktori `/var/lib/autotab-studio` dan `/var/cache/autotab-studio` milik user layanan. Gunakan HTTPS/reverse proxy atau SSH tunnel untuk akses dari perangkat lain; konfigurasi domain mengikuti server yang dipakai.

## YouTube

Input dibatasi ke satu video YouTube yang valid. URL situs lain, playlist, kredensial URL dan alamat jaringan internal tidak diterima. Audio diunduh dengan yt-dlp lalu dipotong lokal, sehingga codec dan waktu mulai diproses konsisten oleh FFmpeg. Batas pengambilan bawaan: video non-live sampai satu jam dan file sampai 200 MB.

Akses YouTube dapat ditolak oleh sumber atau jaringan server. Jika gagal, aplikasi memberi pesan dan tidak membuat analisis palsu. Log operator ada di direktori proyek; jangan membagikan log mentah karena dapat memuat URL media sementara. Pengguna dapat mengunggah file penuh dan tetap memilih potongannya di aplikasi.

## Pengujian

```bash
python3 studio/scripts/install.py --light --dev
studio/.venv/bin/python -m unittest discover -s studio/tests -v
studio/.venv/bin/python studio/scripts/evaluate_audio.py
node --check studio/static/app.js
npm ci --prefix studio
npm test --prefix studio
```

Uji pertama memeriksa aturan musik, penanganan audio, penyimpanan, autentikasi, konflik revisi dan ekspor. Skrip kedua benar-benar menjalankan Basic Pitch pada frasa sintetis dengan referensi yang diketahui. Akurasi pada rekaman nyata tetap perlu dinilai terpisah.

Tes pemutar membutuhkan Node 24 dan memakai jsdom dengan media simulasi. Tes ini memeriksa pergantian sumber, posisi akhir, pemanggilan Play, kontrol bawaan, dan penanganan error; tidak membuktikan keluaran suara pada iPhone.

Operator dapat memeriksa amplitudo file asli/stem tanpa menjalankan model kembali:

```bash
python3 studio/scripts/check_playback.py --project PROJECT_ID
# Opsional: verifikasi pengiriman media dengan cookie sesi melalui HTTPS.
python3 studio/scripts/check_playback.py --project PROJECT_ID --base-url https://your-studio.example
```

Skrip membaca konfigurasi layanan lokal, melaporkan RMS/peak, kanal, downmix mono dan kelengkapan WAV, serta tidak menampilkan token atau cookie. Tanpa `--base-url`, tidak ada permintaan jaringan. Gunakan hanya alamat studio sendiri untuk pemeriksaan HTTPS.

## Komponen dan lisensi

Kode `studio/` ditulis terpisah dari CLI AutoTab lama dan berlisensi [MIT](LICENSE). Tidak menggunakan Tuttut atau Guitab.

- [Demucs](https://github.com/facebookresearch/demucs): MIT; model `htdemucs_6s` dari distribusi resminya.
- [Basic Pitch](https://github.com/spotify/basic-pitch): Apache-2.0; memakai model ONNX resminya.
- [Librosa](https://github.com/librosa/librosa): ISC.
- [yt-dlp](https://github.com/yt-dlp/yt-dlp): Unlicense untuk kode utamanya; dependensi memiliki lisensi masing-masing.
- FFmpeg terpasang sebagai program sistem; lisensinya bergantung pada konfigurasi build.

Lisensi aplikasi ini tidak mengubah lisensi audio, dataset, model atau berkas AutoTab upstream.
