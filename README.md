# 📖 PDF Kitap Çevirmeni

Kendi PDF kitaplarını, konusuna ve lore'una uygun şekilde Türkçeye çeviren sade bir uygulama.
Tamamen ücretsiz: **Gemini ücretsiz API** ve/veya Mac'inde yerel çalışan **Ollama** kullanır.

## Nasıl çalışır?
1. **Analiz:** Kitabın konusu, türü ve üslubu çıkarılır.
2. **Sözlük:** İsimler ve lore terimleri listelenir (genelde İngilizce kalır). Tabloyu istediğin gibi düzenleyebilirsin.
3. **Çeviri:** Kitap bölüm bölüm, sözlük ve bağlam korunarak çevrilir. Yeni terimler sözlüğe otomatik eklenir.
   Yarıda kalırsa "Devam et" ile kaldığı yerden sürer.
4. **İndir:** Okunaklı PDF veya EPUB. Şekil ve grafikler korunur.

## Kurulum (Mac, bir kerelik)
```bash
git clone https://github.com/SarpDervish/PDFTranslatorApp.git
```
Gemini API anahtarını uygulamayı ilk açtığında sol menüdeki **"Gemini API anahtarı"** kutusuna yapıştırıp **Kaydet**'e basman yeterli.
Python yoksa Terminal'de `xcode-select --install` çalıştır.

## Başlatma
Finder'da **`baslat.command`** dosyasına çift tıkla (ilk açılışta gerekli paketleri kurar, tarayıcıda açılır).
İlk seferde macOS izin isterse: dosyaya sağ tık → Aç.

## İsteğe bağlı: Ollama (yerel, sınırsız)
Gemini'nin günlük ücretsiz kotası dolarsa ya da metnin bilgisayardan çıkmasını istemezsen:
```bash
brew install ollama        # veya https://ollama.com adresinden indir
ollama serve &             # uygulama açıksa gerek yok
ollama pull gemma3:12b     # 16 GB+ RAM için iyi bir Türkçe model
```
Uygulamanın sol menüsünden motoru seçebilir ya da "Gemini kotası dolunca Ollama ile devam et" kutusunu işaretleyebilirsin.

## Notlar
- Kitaplar ve çeviri ilerlemesi `~/PDFTranslator/` klasöründe saklanır.
- Gemini modelleri sol menüde virgülle sıralanır; biri yoğunsa sıradaki denenir.
- Gemini'nin ücretsiz katmanında Google gönderilen metni model iyileştirmek için kullanabilir.
- Taranmış (resim) PDF'ler desteklenmez; metin seçilebilir olmalı.
