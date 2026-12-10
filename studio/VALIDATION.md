# AutoTab Studio 0.1 — hasil pengujian

Tanggal: 10 Desember 2026. Lingkungan: Linux x86_64, Python 3.12, CPU.

## Kesimpulan yang didukung hasil uji

Alur pemrosesan audio, penyusunan tab, penyimpanan koreksi, transpose dan ekspor berfungsi dalam lingkungan pengujian. **Ketepatan transkripsi musik belum cukup untuk dianggap sebagai jawaban final tanpa koreksi.** Pengujian menemukan nada tambahan, nada terlewat, dan kesalahan BPM pada salah satu contoh.

Tidak ada klaim akurasi universal atau kemampuan mengidentifikasi seluruh teknik/gear. Pengujian awal di bawah dilakukan sebelum pemasangan; pemeriksaan pemutar setelah pemasangan dicatat terpisah.

## Pemeriksaan aplikasi

| Pemeriksaan | Hasil / cakupan |
|---|---|
| Aturan musik dan posisi fret | 12 tes: transpose, chord/slash bass, capo, tuning, sustain, nada bersamaan, nada kromatis, posisi tidak tersedia |
| Mesin audio dan fitur musik | 15 tes: nada/contour, hening, klik beraturan, pitch tunggal, chord mayor/minor di beberapa register, keterbatasan chord perluasan |
| API dan penyimpanan | 7 tes: upload/FFmpeg, media, revisi, transpose/reset, validasi fret, URL, filename, autentikasi dan origin |
| Sumber dan transpose waveform | 3 tes: normalisasi YouTube, crop mulai bukan nol, pitch berubah dengan durasi dipertahankan |
| Antarmuka JavaScript | Pemeriksaan sintaks dan ID DOM lulus; 10 skenario jsdom lulus tanpa exception |
| Instalasi bersih mode ringan | Pemasang membuat venv baru, memasang dependensi dan mengimpor ONNX/Basic Pitch dengan berhasil |

**37 tes Python** ditambah **10 skenario DOM**. Tes API memakai analyzer deterministik untuk memeriksa kontrak aplikasi; itu bukan pengukuran akurasi model. Pemeriksaan model asli berikut dilakukan terpisah.

Tes DOM menggunakan hasil API GuitarSet yang direkam dan HTTP simulasi. Seluruh 72 nada yang mempunyai posisi dari 75 prediksi dapat dirender. Diuji pula editor, simpan/revision, transpose A→B, penanganan HTTP 422 tanpa membuang draf, serta koreksi BPM/nada dasar. Ini **belum merupakan uji visual browser atau pemutaran audio interaktif pada iPhone**.

## Model asli: Basic Pitch

Frasa petikan sintetis dengan delapan nada diketahui diproses oleh model ONNX resmi:

- Delapan pitch/onset referensi cocok dengan prediksi dalam toleransi 100 ms.
- Model menghasilkan sembilan prediksi: ada satu tambahan.
- Tempo perkiraan 80,75 BPM dibanding jarak onset yang setara 80 BPM.

Ini memeriksa pemasangan dan aliran data, bukan membuktikan akurasi lagu.

## Model asli: Demucs

Model resmi `htdemucs_6s` diunduh melalui loader Demucs yang memeriksa hash. Torch/Torchaudio 2.8 CPU memproses contoh stereo empat detik.

Keenam stem berhasil ditulis dan dibaca sebagai WAV 44,1 kHz stereo, masing-masing empat detik: guitar, bass, drums, vocals, piano, other. Pemeriksaan ini membuktikan fungsi pemisahan berjalan, **bukan mutu isolasi setiap instrumen pada seluruh jenis lagu**.

Tidak ada penonaktifan keselamatan pemuatan model atau penggunaan checkpoint pihak ketiga yang tidak diketahui.

Pemeriksaan alur lengkap melalui API dengan kedua model asli juga lulus: upload → FFmpeg → Demucs → Basic Pitch → posisi fret → tujuh trek media → ekspor → transpose audio/tab → reset. Contoh sintetis tersebut menghasilkan delapan prediksi. Ini tetap pemeriksaan integrasi, bukan klaim akurasi pada lagu.

## Rekaman gitar nyata: GuitarSet

Sumber: [GuitarSet v1.1.0](https://zenodo.org/records/3371780), DOI [10.5281/zenodo.3371780](https://doi.org/10.5281/zenodo.3371780), CC BY 4.0. Audio dan JAMS asli diperoleh dari arsip penerbit. Data uji tidak disertakan di repo.

### Solo: `00_Rock1-130-A_solo_mic.wav`, detik 0–12

Perbandingan satu-lawan-satu dengan pitch MIDI sama dan onset dalam ±100 ms:

| Ukuran | Hasil |
|---|---:|
| Nada referensi | 49 |
| Prediksi | 75 |
| Referensi yang cocok dengan prediksi | 42 |
| Prediksi tanpa pasangan referensi | 33 |
| Nada referensi yang terlewat | 7 |
| BPM perkiraan | 129,2 |
| BPM referensi | 130 |
| Nada dasar perkiraan / referensi | A mayor / A mayor |

Sepuluh prediksi tanpa pasangan berada satu oktaf dari nada referensi di sekitar onset yang sama. Ada pula kesalahan semitone, nada pendek yang terlewat, dan satu prediksi di atas jangkauan gitar standar 24 fret. Nada tanpa posisi tetap terlihat; tidak dihapus agar hasil tampak lebih baik.

Hitungan tersebut **tidak** menilai ketepatan durasi, teknik, atau posisi asli senar/fret. Data ini bukan benchmark held-out: kemungkinan pernah ada dalam data pelatihan model belum dikecualikan.

### Accompaniment: `00_Rock1-130-A_comp_mic.wav`, detik 0–12

Anotasi chord referensi: A sampai sekitar 7,38 detik, D sampai sekitar 11,08 detik, kemudian A.

Chroma STFT awal menghasilkan label perluasan yang tidak didukung dengan baik. Versi akhir memakai CQT-CENS dan kosakata mayor/minor. Hasil akhir:

| Detik | Perkiraan |
|---|---|
| 0–6,01 | A |
| 6,01–7,29 | Belum pasti |
| 7,29–9,59 | D |
| 9,59–10,17 | Belum pasti |
| 10,17–10,75 | D |
| 10,75–12 | A |

Nada dasar A sesuai. **Tempo 103,36 BPM masih salah dibanding referensi 130 BPM**; hasil tersebut tidak diganti dengan nilai referensi. Pengguna dapat mengoreksinya.

Setelah kedua hasil direduksi ke chord mayor/minor dasar, kesesuaian chart contoh accompaniment meningkat dari sekitar 6,15 menjadi 9,72 detik dari 12 detik. Akan tetapi hasil terhadap chart pada solo tidak membaik; melodi solo memang belum tentu membunyikan chord pengiring lengkap. Ini bukan bukti perbaikan universal.

CENS meratakan fitur selama sekitar satu detik. Batas perpindahan chord tetap perkiraan, dan chord 7/sus/dll memerlukan koreksi manual.

## Transpose dan ekspor

- Label `C Am F G` naik dua semitone menjadi `D Bm G A`.
- Nada MIDI bergeser dua semitone dan posisi fret dihitung kembali dengan tuning/capo yang sama.
- Audio memakai Rubber Band dalam mode kualitas tinggi bila tersedia, dengan librosa sebagai alternatif.
- Pengujian waveform 440 Hz yang dinaikkan dua semitone menghasilkan puncak sekitar 494 Hz, sesuai target sekitar 493,88 Hz dalam toleransi pengujian; durasi tetap.
- Ekspor TXT, MIDI dan JSON dari proyek audio nyata berhasil; reset mengembalikan daftar nada analisis asli.
- Ekspor MIDI berisi pitch/timing. Kontur, teknik dan posisi rinci tersedia di JSON.

## Pemeriksaan keluhan pemutar, 10 Desember 2026

File yang benar-benar dilayani VPS diunduh melalui sesi browser terautentikasi. Pada proyek sintetis 10 detik, kedua file lengkap, PCM16 stereo 44,1 kHz:

| Media | RMS | Peak | Hasil downmix mono |
|---|---:|---:|---|
| Audio asli | −19,41 dBFS | −6,46 dBFS | Tidak ada pembatalan fase; kanal identik |
| Gitar hasil pemisahan | −73,35 dBFS | −41,30 dBFS | Sangat pelan, bukan digital silence |

Kode yang sedang tayang memilih Gitar secara otomatis. Selain itu, bug posisi akhir direproduksi di browser: audio selesai pada 10/10 detik, pergantian sumber menempatkan audio baru pada 9,99/10 detik, dan Play langsung berakhir. File asli mempunyai sinyal normal; observasi browser menunjukkan `readyState=4`, tidak muted, dan tanpa media error. Ini belum membuktikan suara terdengar pada perangkat pengguna.

Perbaikan memilih Audio asli pada awal proyek, mengembalikan posisi sumber berikutnya ke nol setelah audio selesai, mempertahankan posisi di tengah audio, serta menyediakan kontrol audio bawaan dan pesan kegagalan yang lebih khusus. **16 skenario DOM/controller lulus**, menggunakan media simulasi. **8 tes API lulus** termasuk tambahan login cookie HTTPS tanpa Bearer, WAV bernada 440 Hz setelah FFmpeg, rentang byte HTTP 206 yang cocok, dan penolakan 401 setelah cookie dihapus. Hasil ini perlu dilengkapi verifikasi sesudah pemasangan perbaikan dan percobaan suara pada perangkat pengguna.

## Belum terverifikasi atau belum tersedia

- Unduhan audio dari contoh YouTube tertahan permintaan konfirmasi anti-bot. Pembacaan metadata saja tidak dianggap keberhasilan memperoleh audio.
- Pengguna melaporkan audio belum terdengar pada iPhone; penyelesaian keluhan perlu dikonfirmasi sesudah perbaikan pemutar dipasang.
- Teknik gitar otomatis, pengenalan efek, amp, kabinet, merek serta setting asli belum tersedia.

## Mengulang pemeriksaan

```bash
studio/.venv/bin/python -m unittest discover -s studio/tests -v
studio/.venv/bin/python studio/scripts/evaluate_audio.py
studio/.venv/bin/python studio/scripts/smoke_project.py --with-stems
node --check studio/static/app.js
npm ci --prefix studio
npm test --prefix studio
```

Utamakan kegunaan draf dan beban koreksi pada rekaman yang benar-benar hendak dipelajari. Penambahan model berikutnya perlu menunjukkan peningkatan pada contoh lain, bukan hanya pada dua potongan GuitarSet yang digunakan selama pengembangan ini.
