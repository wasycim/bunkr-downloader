"""Command-line argument parsing and configuration."""

from argparse import ArgumentParser, Namespace

from src.config import DEFAULT_CONNECTIONS, MAX_RETRIES, apply_config_file_defaults
from src.version import get_version_string


def add_common_arguments(parser: ArgumentParser) -> None:
    """Tum giris noktalarinda ortak kullanilan CLI argumanlarini tanimlar."""
    parser.add_argument(
        "--custom-path",
        type=str,
        default=None,
        help="Indirilen dosyalarin kaydedilecegi ozel ana klasor yolu.",
    )
    parser.add_argument(
        "--no-download-folder",
        action="store_true",
        default=None,
        help="'Downloads' alt klasoru olusturmadan dogrudan hedef klasore kaydeder.",
    )
    parser.add_argument(
        "--no-album-folder",
        action="store_true",
        default=None,
        help=(
            "'ALBUM_ADI (ALBUM_ID)' alt klasoru acmadan dosyalari dogrudan "
            "indirme klasorune kaydeder."
        ),
    )
    parser.add_argument(
        "--disable-ui",
        action="store_true",
        default=None,
        help="Canli terminal arayuzunu kapatip sade satir kaydi basar.",
    )
    parser.add_argument(
        "--disable-disk-check",
        action="store_true",
        default=None,
        help="Baslangictaki bos disk alani kontrolunu devre disi birakir.",
    )
    parser.add_argument(
        "--disable-server-check",
        action="store_true",
        default=None,
        help=(
            "Sunucu durum kontrolunu kapatir ve cevrimdisi gorunen alan adlarindan "
            "da indirme denemesine izin verir."
        ),
    )
    parser.add_argument(
        "--clean-name",
        action="store_true",
        default=None,
        help="Sunucudaki benzersiz kimlik eki olmadan orijinal dosya adini korur.",
    )
    parser.add_argument(
        "--sort-by-type",
        action="store_true",
        default=None,
        help=(
            "Her album icinde dosyalari turlerine gore alt klasorlere ayirir "
            "(Videos, Images, Audio, Archives, Other)."
        ),
    )
    parser.add_argument(
        "--refresh",
        action="store_true",
        default=None,
        help=(
            "Yeni eklenen ogeleri yakalamak icin album sayfalarini yeniden tarar; "
            "diskte zaten bulunan dosyalari yine atlar."
        ),
    )
    parser.add_argument(
        "--max-retries",
        type=int,
        default=None,
        help=(
            "Tek bir dosya indirmesi icin maksimum tekrar deneme sayisi "
            f"(varsayilan: {MAX_RETRIES})."
        ),
    )
    parser.add_argument(
        "--connections",
        type=int,
        default=None,
        help=(
            "Parcali indirmeler icin paralel baglanti sayisi "
            f"(varsayilan: {DEFAULT_CONNECTIONS}). 1 verilirse parcali indirme kapanir."
        ),
    )
    parser.add_argument(
        "--rate-limit",
        type=float,
        default=None,
        metavar="KB/S",
        help=(
            "Tum baglantilar arasinda paylasilan maksimum indirme hizi limiti "
            "(KB/sn, varsayilan: sinirsiz)."
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=None,
        help=(
            "Hicbir dosya indirmeden sadece indirilecek dosyalari, boyutlari ve "
            "filtre/atlama durumlarini onizler."
        ),
    )
    parser.add_argument(
        "--max-concurrent-urls",
        type=int,
        default=None,
        metavar="N",
        help=(
            "URLs.txt icinden ayni anda islenecek album sayisi (varsayilan: 1 = sirayla). "
            "1 ustundeki degerlerde canli ilerleme paneli yerine sade log modu kullanilir."
        ),
    )
    parser.add_argument(
        "--config",
        type=str,
        default=None,
        metavar="YOL",
        help=(
            "Varsayilan ayarlari iceren TOML dosyasi yolu (varsayilan: ./bunkr.toml). "
            "Komut satiri bayraklari her zaman config dosyasina baskin gelir."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=get_version_string(),
        help="Surum bilgisini gosterir ve cikar.",
    )


def setup_parser(
        *,
        include_url: bool = False,
        include_filters: bool = False,
        include_batch: bool = False,
    ) -> ArgumentParser:
    """Secili calisma moduna gore CLI parser olusturur."""
    parser = ArgumentParser(description="bunkr-final komut satiri secenekleri.")

    if include_url:
        parser.add_argument("url", type=str, help="Indirilecek tekil Bunkr URL'si")

    if include_batch:
        parser.add_argument(
            "input_urls_file",
            nargs="?",
            default=None,
            metavar="URLS_DOSYASI",
            help="Istege bagli URL listesi .txt dosyasi yolu (varsayilan: URLs.txt).",
        )
        parser.add_argument(
            "-f",
            "--urls-file",
            dest="urls_file",
            type=str,
            default=None,
            metavar="YOL",
            help="Indirilecek URL'lerin bulundugu .txt dosyasi yolu (varsayilan: URLs.txt).",
        )
        parser.add_argument(
            "--mark-completed",
            action="store_true",
            default=None,
            help=(
                "Basariyla tamamlanan URL'leri indirme sonunda listede "
                "'# [DONE]' olarak isaretler."
            ),
        )

    if include_filters:
        parser.add_argument(
            "--ignore",
            type=str,
            nargs="+",
            default=None,
            help="Dosya adinda bu kelimelerden biri gecen dosyalari atlar.",
        )
        parser.add_argument(
            "--include",
            type=str,
            nargs="+",
            default=None,
            help="Yalnizca dosya adinda bu kelimelerden biri gecen dosyalari indirir.",
        )

    add_common_arguments(parser)
    return parser


def parse_arguments(*, common_only: bool = False, batch: bool = False) -> Namespace:
    """Full argument parser (including URL, filters, batch options, and common).

    After parsing, any flag left unset on the command line is filled in from bunkr.toml
    (if present) and finally from built-in defaults -- see apply_config_file_defaults.
    """
    if batch:
        parser = setup_parser(include_filters=True, include_batch=True)
    elif common_only:
        parser = setup_parser()
    else:
        parser = setup_parser(include_url=True, include_filters=True)

    args = parser.parse_args()
    if getattr(args, "input_urls_file", None) and getattr(args, "urls_file", None) is None:
        args.urls_file = args.input_urls_file

    return apply_config_file_defaults(args)
