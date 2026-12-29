# GOD MODE Bitget Scanner (Android)

Masaüstü tarayıcının Android sürümü. Skor motoru Python (`app/src/main/python/engine.py`), arayüz Kotlin.

## APK alma
1. Bu klasörün **içindekileri** (`.github` dahil) bir GitHub deposunun köküne yükleyin (özel depo önerilir).
2. **Actions** sekmesinde "APK Derle" otomatik başlar (veya **Run workflow**).
3. Biten çalışmanın altındaki **GodModeScanner-apk** dosyasını indirin, zip'i açın, `app-debug.apk` dosyasını telefona kurun.
4. İlk açılışta bildirim iznini ve pil optimizasyonu muafiyetini onaylayın.

## Bilmeniz gerekenler
- Android 7.0 ve üzeri.
- Tarama, kalıcı bildirimle arka planda sürer; **Durdur** ile kapanır. Pil ve mobil veri tüketimi yüksektir.
- Her derleme farklı imzalanır; güncellemeden önce eski uygulamayı kaldırmanız gerekir (ayarlar silinir).
  Sabit imza için bir `debug.keystore` dosyasının base64 halini `DEBUG_KEYSTORE_BASE64` secret'i olarak ekleyin.
- Telegram token'ı yalnızca uygulamanın özel alanında tutulur.
