# bunkr-final

> **wasycim** için hazırlanmış; lisanssız, tamamen kişisel kullanıma özel, çoklu albüm destekli ve otomatik klasörlemeli Bunkr indirme sistemi.

`bunkr-final`, bir `.txt` dosyasına alt alta eklediğiniz Bunkr albüm ve dosya linklerini sırasıyla tarayıp her albümü kendi klasörüne ayıran, paralel parçalı indirme ve kaldığı yerden devam etme desteğine sahip gelişmiş bir komut satırı aracıdır.

---

## İçindekiler

- [Öne Çıkan Özellikler](#öne-çıkan-özellikler)
- [Kurulum](#kurulum)
- [Hızlı Kullanım (3 Adım)](#hızlı-kullanım-3-adım)
- [`URLs.txt` Kullanım Rehberi](#urlstxt-kullanım-rehberi)
- [Sistemin İşleyişi (Adım Adım)](#sistemin-işleyişi-adım-adım)
- [Klasör ve Dosya Mimarisi](#klasör-ve-dosya-mimarisi)
- [`bunkr.toml` Ayarları ve CLI Parametreleri](#bunkrtoml-ayarları-ve-cli-parametreleri)
- [Tekil URL İndirme (`downloader.py`)](#tekil-url-indirme-downloaderpy)
- [Sorun Giderme ve Kayıtlar](#sorun-giderme-ve-kayıtlar)

---

## Öne Çıkan Özellikler

- **Toplu Liste İşleme (`URLs.txt`):** Alt alta eklenen yüzlerce albüm veya tekil medya URL'sini sırayla işler; boş satırları, `#` yorumlarını ve tekrar eden linkleri otomatik ayıklar.
- **Albüm Albüm, Klasör Klasör Düzenleme:** Her albüm kendi adıyla ve kimliğiyle (`Downloads/<Albüm Adı> (<Albüm ID>)/`) ayrı klasöre kaydedilir. Windows için geçersiz karakterler (`\ / : * ? " < > |`), sondaki nokta/boşluklar ve ayrılmış sistem adları güvenli hale getirilir.
- **Kategori Gruplama (`[Klasör Adı]`):** `URLs.txt` içinde `[Favoriler]` gibi başlıklar açarak albümleri kategori alt klasörlerine ayırabilirsiniz.
- **Türlere Göre Alt Klasörleme (`--sort-by-type`):** İsterseniz her albümün içindeki dosyaları uzantısına göre otomatik olarak `Videos/`, `Images/`, `Audio/`, `Archives/` ve `Other/` klasörlerine böler.
- **Hızlı Çoklu Sayfa Tarama:** Binlerce öğe ve yüzlerce sayfa içeren büyük albümlerde sayfaları 8 eşzamanlı işçiyle tarar ve CMD ekranında canlı tarama ilerlemesini gösterir.
- **Parçalı (Chunked) Paralel İndirme & Kaldığı Yerden Devam:** Büyük dosyalarda (`>= 64 MB`, sunucu `Accept-Ranges: bytes` destekliyorsa) dosyayı iş parçacıklarına bölerek `.partN` geçici dosyalarına indirir; kesinti olursa sonraki çalıştırmada tamamlanmış parçaları atlayıp kaldığı yerden devam eder.
- **Kalıcı Albüm Durumu (`.bunkr_state.json`):** İndirilen dosyalar her albüm klasöründeki `.bunkr_state.json` dosyasında tutulur; listeyi tekrar çalıştırdığınızda diskte mevcut olan dosyalar ağ isteği atılmadan anında atlanır.
- **Ayna Alan Adı (Mirror) ve Hata Dayanıklılığı:** Ana alan adı (`bunkr.bz`, `bunkr.tv`, `bunkr.pw`, `bunkrr.xyz` vb.) 403/5xx veya bağlantı zaman aşımı verirse yedek Bunkr alan adlarını otomatik dener. Tek bir dosya veya sayfa hatasında tüm albüm durmaz.
- **Tam CMD Takibi ve Özet Rapor:** Kuyruk ilerlemesi (`Kuyruk X/Y`), aktif albüm ve dosya sayısı (`Tamamlanan/Toplam`), anlık hız/kalan süre, kalıcı albüm sonuç satırları ve kapanışta albüm bazlı özet tablo gösterir; başarısız linkleri `failed_urls.txt` dosyasına ayırır.

---

## Kurulum

### Gereksinimler

- **Python 3.11+** (önerilen: 3.12 veya 3.13)
- `requirements.txt` içindeki paketler: `aiohttp`, `beautifulsoup4`, `Requests`, `rich`

### Adımlar

1. Proje klasöründe (`bunkr-final`) bir terminal / CMD açın.
2. Bağımlılıkları yükleyin:

```bash
pip install -r requirements.txt
```

---

## Hızlı Kullanım (3 Adım)

1. **`URLs.txt` dosyasını açın** ve indirmek istediğiniz linkleri alt alta yapıştırın:
   ```txt
   https://bunkr.bz/a/ORkehm65
   https://bunkr.si/a/PUK068QE
   ```
2. **Başlatın:**
   - Windows'ta doğrudan **[`baslat.bat`](baslat.bat)** dosyasına çift tıklayın, **veya**
   - Terminalden çalıştırın:
     ```bash
     python main.py
     ```
3. **Sonucu izleyin:** İndirilen albümler otomatik olarak `Downloads/<Albüm Adı> (<ID>)/` klasörlerine kaydedilir. İşlem sonunda tüm albümlerin özet tablosu ekrana basılır.

---

## `URLs.txt` Kullanım Rehberi

`URLs.txt` dosyası UTF-8 (BOM dahil, Windows Not Defteri uyumlu) olarak okunur.

| Satır Biçimi | Ne Yapar? |
| :--- | :--- |
| `https://bunkr.bz/a/ORkehm65` | Albümü `Downloads/<Albüm Adı> (ORkehm65)/` klasörüne indirir. |
| `https://bunkr.fi/f/gBrv5f8tAGlGW` | Tekil medya dosyasını doğrudan `Downloads/` içine indirir. |
| `bunkr.bz/a/ORkehm65` veya `http://...` | Otomatik olarak `https://` biçimine normalize edilir. |
| `# yorum`, `// yorum`, `; yorum` | Yorum satırı olarak yok sayılır. |
| `https://bunkr.bz/a/ORkehm65  # not` | Satır sonundaki `# ...` yorumu temizlenip URL alınır. |
| `[Favoriler]` | Altındaki URL'leri `Downloads/Favoriler/<Albüm Adı> (<ID>)/` altına gruplar. |
| `[]` veya `[default]` | Kategori grubunu kapatıp tekrar ana `Downloads/` köküne döner. |

> [!TIP]
> Birden fazla listeniz varsa farklı `.txt` dosyaları kullanabilirsiniz:
> ```bash
> python main.py ozel_liste.txt
> # veya
> python main.py -f ozel_liste.txt
> ```

---

## Sistemin İşleyişi (Adım Adım)

`bunkr-final` arka planda modüler bir boru hattı (pipeline) olarak çalışır:

```mermaid
flowchart TD
    A["1. Baslangic: main.py + baslat.bat"] --> B["2. Ayarlar: CLI Bayraklari > bunkr.toml > Varsayilanlar"]
    B --> C["3. Liste Okuma: URLs.txt ayristirilir ve Backups/ icine yedeklenir"]
    C --> D["4. Sira ile Islenir (1/N -> N/N)"]
    D --> E["5. Oturum & Klasor Hazirlama: Sayfa cekilir, mirror fallback denenir, hedef klasor acilir"]
    E --> F{"6. .bunkr_state.json var mi?"}
    F -- "Evet (--refresh kapali)" --> G["Kayitli sayfa listesi ve tamamlanan dosyalar yuklenir"]
    F -- "Hayir veya --refresh acik" --> H["8 eszamanli isci ile tum sayfalar taranir"]
    G --> I["7. Indirme Havuzu (AlbumDownloader + MediaDownloader)"]
    H --> I
    I --> J{"Boyut >= 64 MB ve Range var mi?"}
    J -- "Evet" --> K["Parcali Indirme (.partN + .bunkrparts -> birlestir)"]
    J -- "Hayir" --> L["Tekli Akis Indirme (.temp -> hedef dosya)"]
    K --> M["Dosya tarihini (mtime) kaynak yukleme tarihine ayarla"]
    L --> M
    M --> N["8. Sonuc & Rapor: CMD ozet tablosu, session.log, failed_urls.txt"]
```

### Detaylı Aşamalar

1. **Ayar Çözümleme (`src/config.py`, `src/misc/args_utils.py`):**
   Komut satırı parametreleri okunur; verilmemiş parametreler `bunkr.toml` dosyasından, orada da yoksa yerleşik varsayılanlardan doldurulur. Öncelik sırası: `CLI > bunkr.toml > Varsayılan`.
2. **Liste Ayrıştırma ve Yedekleme (`src/services/batch_utils.py`, `src/misc/file_utils.py`):**
   `URLs.txt` yoksa otomatik oluşturulur. Geçerli URL varsa çalıştırma öncesi `Backups/<dosya>_<tarih>.bak` yedeği alınır. Geçersiz satırlar `session.log` dosyasına not edilip atlanır; tekrar eden linkler filtrelenir.
3. **Sayfa Bağlantısı ve Ayna Geçişi (`src/misc/general_utils.py`, `src/misc/url_utils.py`):**
   `fetch_page_with_url` tarayıcı benzeri başlıklarla (`DEFAULT_HEADERS`) bağlanır. 403, 5xx veya zaman aşımı durumunda `bunkr.cr`, `bunkr.si`, `bunkr.fi`, `bunkr.ru` ayna alan adlarını sırayla dener ve çalışan alan adını sonraki öğe isteklerinde de korur.
4. **Albüm Sayfası Tarama (`src/crawlers/crawler_utils.py`, `src/crawlers/date_utils.py`):**
   Tek sayfalı albümler anında çözülür; çok sayfalı büyük albümlerde `?page=2..N` sayfaları 8 eşzamanlı görevle taranır ve öğe yükleme tarihleri çıkarılır.
5. **İmza Alma ve İndirme (`src/crawlers/api_utils.py`, `src/downloaders/`):**
   Her medya sayfasından `jsCDN` değişkeni veya `data-file-id` üzerinden indirme bağlantısı alınır ve `BUNKR_API` aracılığıyla imzalı URL üretilir.
   - `>= 64 MB`, `Accept-Ranges: bytes` ve `connections > 1` ise iş çalan (work-stealing) `ThreadPoolExecutor` ile `.partN` parçaları indirilir, `.bunkrparts` plan dosyasıyla doğrulandıktan sonra `.temp` üzerinden hedef dosyaya birleştirilir.
   - Küçük dosyalarda tekil akışla `.temp` üzerinden indirilir; geçici ağ hataları üstel bekleme (exponential backoff) ile tekrar denenir.
   - İndirme tamamlandığında dosya değişiklik zamanı (`mtime`) Bunkr üzerindeki yükleme tarihine eşitlenir.
6. **Durum Kaydı ve Önbellek (`src/managers/state_manager.py`, `src/downloaders/album_downloader.py`):**
   Her albüm klasörüne `.bunkr_state.json` yazılır (büyük albümlerde disk yormamak için toplu/periyodik yazım uygulanır). Aynı albüm tekrar çalıştırıldığında diskte mevcut dosyalar ağ isteği atılmadan atlanır.
7. **Canlı CMD Paneli ve Kapanış Özeti (`src/managers/`):**
   Kuyruk durumu, aktif albüm/dosya ilerlemesi ve son işlem kayıtları alt panelde canlı güncellenirken, her biten albümün sonucu kalıcı satır olarak üst ekrana yazılır. Tüm kuyruk bittiğinde albüm bazlı genel tablo basılır.

---

## Klasör ve Dosya Mimarisi

```text
bunkr-final/
├── main.py                      # Toplu (.txt) indirme ana giris noktasi
├── downloader.py                # Tekil URL indirme CLI giris noktasi ve oturum yonetimi
├── baslat.bat                   # Windows icin cift tiklanabilir baslatici
├── URLs.txt                     # Kullanici tarafindan linklerin eklendigi liste dosyasi
├── bunkr.toml                   # Kisisel varsayilan ayar dosyasi
├── requirements.txt             # Gerekli Python kutuphaneleri
├── README.md                    # Turkce dokumantasyon
├── src/
│   ├── config.py                # Sabitler, endpoint'ler, TOML alanlari, medya uzanti gruplari
│   ├── enums.py                 # URL turleri, HTTP durum kodlari, gorev sonuc nedenleri
│   ├── models.py                # Veri modelleri (UrlEntry, AlbumInfo, AlbumResult, SessionInfo...)
│   ├── version.py               # Surum ve sahip bilgisi (bunkr-final v1.0.0 - wasycim)
│   ├── crawlers/
│   │   ├── api_utils.py         # CDN degisken cozumleme ve imzali indirme API istemcisi
│   │   ├── crawler_utils.py     # Album sayfalama tarayici ve oge dosya adi/link cikarici
│   │   └── date_utils.py        # Oge yukleme tarihlerini ayiklama
│   ├── downloaders/
│   │   ├── album_downloader.py  # Sinirli isci havuzu, onbellek atlama, state flush, tekrar deneme
│   │   ├── media_downloader.py  # Tekil/parcali indirme akisi, backoff ve alt alan adi kontrolu
│   │   └── download_utils.py    # Byte-range parcalama, .partN birlestirme, progress aktarimi
│   ├── managers/
│   │   ├── live_manager.py      # Canli CMD arayuzu, kalici satir baskisi ve alt ozet cubugu
│   │   ├── progress_manager.py  # Kuyruk, album, sayfa tarama ve dosya ilerleme cubuklari
│   │   ├── log_manager.py       # Kayit tablosu (Saat / Olay / Detaylar)
│   │   ├── summary_manager.py   # Indirilen / Atlanan / Basarisiz sayaclari ve delta hesabi
│   │   ├── state_manager.py     # .bunkr_state.json okuma ve yazma
│   │   └── rate_limiter.py      # Token-bucket tabanli toplam indirme hiz sinirlayici
│   ├── misc/
│   │   ├── args_utils.py        # Komut satiri argumanlari ve bunkr.toml eslestirme
│   │   ├── bunkr_utils.py       # Sunucu/alt alan adi durum kontrolu
│   │   ├── file_utils.py        # Klasor/dosya adi temizleme, tur klasorleme, yedekleme, log
│   │   ├── general_utils.py     # Async sayfa cekme, mirror fallback ve disk alani kontrolu
│   │   └── url_utils.py         # URL normalizasyonu, tur tespiti, albüm adi ve mojibake tamiri
│   └── services/
│       ├── batch_utils.py       # URLs.txt okuma/dogrulama, failed_urls.txt, [DONE] isaretleme
│       ├── dry_run.py           # Indirmeden onizleme tablosu olusturma
│       └── run_utils.py         # Sirali ve eszamanli toplu calistirma orkestrasyonu
└── tests/
    └── test_batch_pipeline.py   # Birim ve entegrasyon testleri
```

---

## `bunkr.toml` Ayarları ve CLI Parametreleri

Tüm seçenekler hem [bunkr.toml](bunkr.toml) içinde kalıcı olarak hem de komut satırında bayrak olarak kullanılabilir:

| CLI Parametresi | `bunkr.toml` Anahtarı | Varsayılan | Açıklama |
| :--- | :--- | :--- | :--- |
| `-f`, `--urls-file YOL` | `urls_file` | `"URLs.txt"` | Toplu indirmede okunacak `.txt` dosyası (`main.py` için pozisyonel argüman olarak da verilebilir). |
| `--custom-path YOL` | `custom_path` | `None` | İndirmelerin kaydedileceği özel ana klasör yolu. |
| `--no-download-folder` | `no_download_folder` | `false` | `Downloads/` alt klasörünü atlar. |
| `--no-album-folder` | `no_album_folder` | `false` | Albüm klasörü açmadan doğrudan hedef klasöre indirir. |
| `--sort-by-type` | `sort_by_type` | `false` | Albüm içinde dosyaları `Videos/`, `Images/`, `Audio/`, `Archives/`, `Other/` klasörlerine ayırır. |
| `--clean-name` | `clean_name` | `false` | Sunucu UUID eki olmadan orijinal dosya adını korur (çakışmalara `(1)`, `(2)` ekler). |
| `--refresh` | `refresh` | `false` | Daha önce taranmış albümleri yeni eklenen dosyalar için yeniden tarar (mevcut dosyaları yine atlar). |
| `--mark-completed` | `mark_completed` | `false` | Tamamen başarılı biten URL'leri `.txt` içinde `# [DONE]` olarak yorum satırına çevirir. |
| `--ignore KELİME ...` | `ignore` | `None` | Adında belirtilen kelimelerden biri geçen dosyaları indirmez. |
| `--include KELİME ...` | `include` | `None` | Sadece adında belirtilen kelimelerden biri geçen dosyaları indirir. |
| `--connections N` | `connections` | `4` | Parçalı indirme bağlantı sayısı (`1` verilirse parçalı indirme kapanır). |
| `--max-retries N` | `max_retries` | `5` | Tek dosya indirmesi için maksimum tekrar deneme sayısı. |
| `--rate-limit KB/S` | `rate_limit` | `None` | Toplam indirme hız limiti (KB/sn). |
| `--max-concurrent-urls N` | `max_concurrent_urls` | `1` | Aynı anda işlenecek URL sayısı (`1` = sırayla, canlı arayüz açık). |
| `--dry-run` | `dry_run` | `false` | İndirme yapmadan dosyaları, boyutları ve hedef klasörü önizler. |
| `--disable-ui` | `disable_ui` | `false` | Canlı panel yerine düz satır log modunu kullanır. |
| `--disable-disk-check` | `disable_disk_check` | `false` | Başlangıçtaki minimum 4 GB boş alan kontrolünü kapatır. |
| `--disable-server-check` | `disable_server_check` | `false` | Çevrimdışı işaretlenen alt alan adlarından da indirme denemesine izin verir. |
| `--config YOL` | — | `./bunkr.toml` | Alternatif bir TOML ayar dosyası belirtir. |
| `--version` | — | — | `bunkr-final` sürüm bilgisini gösterir. |

### Pratik Komut Örnekleri

```bash
# Standart toplu indirme (URLs.txt)
python main.py

# Dosyaları her albüm içinde Videos/Images/Archives diye ayırarak indir
python main.py --sort-by-type

# İndirmeden önce nelerin ineceğini gör
python main.py --dry-run

# Sadece .mp4 dosyalarını indir, "sample" geçenleri atla
python main.py --include .mp4 --ignore sample

# Hızı 2500 KB/sn ile sınırla ve biten albümleri URLs.txt içinde [DONE] işaretle
python main.py --rate-limit 2500 --mark-completed

# Daha önce indirilen albümlere yeni dosya eklenmiş mi kontrol et
python main.py --refresh

# Önceki çalıştırmada hata veren linkleri tekrar dene
python main.py -f failed_urls.txt
```

---

## Tekil URL İndirme (`downloader.py`)

`URLs.txt` düzenlemeden tek bir albüm veya dosya indirmek isterseniz doğrudan `downloader.py` kullanabilirsiniz:

```bash
python downloader.py https://bunkr.bz/a/ORkehm65
python downloader.py https://bunkr.fi/f/gBrv5f8tAGlGW --clean-name
python downloader.py https://bunkr.bz/a/ORkehm65 --dry-run
```

---

## Sorun Giderme ve Kayıtlar

- **`failed_urls.txt`:** Bir çalıştırmada tamamen indirilemeyen veya erişilemeyen URL olursa proje klasöründe `failed_urls.txt` oluşur. `python main.py -f failed_urls.txt` ile yalnızca sorunlu linkleri tekrar deneyebilirsiniz. Tüm linkler başarıyla tamamlandığında bu dosya otomatik temizlenir.
- **`session.log`:** Tüm oturum başlangıçları, geçersiz URL satırları, atlanan veya başarısız olan dosyaların ayrıntılı hataları bu dosyaya eklenir.
- **`Backups/`:** `main.py` her indirme oturumundan önce aktif `.txt` listenizin tarih damgalı bir `.bak` yedeğini `Backups/` klasörüne kaydeder.
- **Yarım kalan büyük dosyalar (`.partN` / `.temp`):** İndirme sırasında internet kesilirse veya pencereyi kapatırsanız geçici parçalar silinmez; aynı albümü tekrar çalıştırdığınızda tamamlanmış parçalar yeniden indirilmeden devam edilir.
- **Testleri çalıştırma:**
  ```bash
  python -m unittest discover -s tests -v
  ```
