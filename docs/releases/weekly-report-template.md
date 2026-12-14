## Kararlar ve saha kanıtları

| Konu | Karar veya durum | Onaylayan | Tarih | Kanıt |
| --- | --- | --- | --- | --- |
| Sürüm kararı, risk, kapsam ve öncelik | Doğrulanamadı | — | — | — |
| Fiziksel test | Doğrulanamadı | — | — | — |
| Arşiv ve dal silme onayı | Doğrulanamadı | — | — | — |
| Render deployment SHA ve imaj digest’i | Doğrulanamadı | — | — | — |

## Kullanım

Cuma raporunu, GitHub erişimi olan bir çalışma kopyasında üret. Komutlar `origin` ve oturum açmış `gh` gerektirir. `--branch` ve `--tag` değerlerini raporlanacak dal ve sürüm etiketiyle değiştir.

```sh
python3 tools/release/documentation_gate.py generate \
  --branch AKTIF_DAL --tag SURUM_ETIKETI > haftalik-surum-raporu.md

python3 tools/release/documentation_gate.py verify \
  --branch AKTIF_DAL --tag SURUM_ETIKETI haftalik-surum-raporu.md
```

Karar tablosunu kanıtla doldur. Uygulanmayan kararları gerekçesi ve onayıyla kaydet. Kapanış öncesi aynı dal ve etiketle doğrulamayı yeniden çalıştır.

| Çıkış kodu | Kapı sonucu |
| --- | --- |
| 0 | **PASS**. Completion Gate ilerleyebilir. |
| 1 | **BLOCKED**. Raporu güncelle veya doğrulama hatasını gider. |
| 2 | **CONDITIONAL**. Eksik kanıtı takip et ve kapanış kaydını açık tut. |
