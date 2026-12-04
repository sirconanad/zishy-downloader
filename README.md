# zishy-downloader

Python downloader for paid Zishy (https://www.zishy.com) galleries.

Downloads the gallery zip from `/albums/SLUG/download`, saves the album page and
its description, extracts the photos into a dated folder, and downloads the
bonus video when present.

Works against Zishy's current Cloud frontend (Akamai Connected Cloud) and its
redesigned gallery layout by impersonating a real browser TLS/HTTP2 fingerprint,
and logs in fresh with your account instead of relying on stale cookie files.

## Requirements

- Python 3.8+
- [curl_cffi](https://github.com/lexiforest/curl_cffi) (browser TLS impersonation)
- [BeautifulSoup4](https://www.crummy.com/software/BeautifulSoup/) + lxml
- A paid Zishy subscription

## Installation

```bash
git clone git@github.com:sirconanad/zishy-downloader.git
cd zishy-downloader
python3 -m pip install --upgrade curl_cffi beautifulsoup4 lxml
```

## Configuration

Create a `.env` file in the script directory with your login:

```bash
ZISHY_EMAIL=you@example.com
ZISHY_PASSWORD=your-password
```

`.env` is git-ignored and never committed. Alternatively, export the same
variables in your environment or pass `--email` / `--password` on the command
line.

## Usage

The gallery can be given as a positional argument or with `--gallery`. It may
be a gallery **number**, a **slug/name**, or a path to an existing zip.

By gallery number (resolves the album slug automatically):

```bash
./zishy.py 2804
```

By gallery slug or name:

```bash
./zishy.py 2804-marie-gaudin-texas-tittlemouse-1
./zishy.py jody-naitos-fancy-freest-1
./zishy.py --gallery jody-naitos-fancy-freest-1
```

From an already-downloaded zip file:

```bash
./zishy.py ./2804-marie-gaudin-texas-tittlemouse-1.zip
```

### Options

| Option | Description |
| ------ | ----------- |
| `--gallery` | Gallery number, slug/name (alternative to the positional argument) |
| `--email` / `--password` | Override credentials (default: `$ZISHY_EMAIL` / `$ZISHY_PASSWORD` or `.env`) |
| `--output_dir DIR` | Download directory (default: script directory) |
| `--cookies FILE` | Cookie file path (default: `.zishy_cookies.txt` next to the script) |
| `--no-video` | Skip bonus video download |

## Output

For gallery `2804`, the script produces:

```
2804 Marie Gaudin Texas Tittlemouse 1 (2026-11-23)/   # extracted photos
2804-marie-gaudin-texas-tittlemouse-1.html            # album page
2804-marie-gaudin-texas-tittlemouse-1.txt             # description
2804-marie-gaudin-texas-tittlemouse-1.zip             # gallery archive
```

If the gallery has a bonus video, it is saved as `<album-id>-<basename>.mp4`
(for example `2800-jamila_sedano_pastel.mp4`).

## Gallery numbering

Numbered galleries are zero-padded to four digits so that zips, extracted
directories, and videos sort correctly (for example gallery `838` is stored as
`0838-carmen-callaway-we-love-stuff.zip` and `0838 Carmen Callaway We Love Stuff
(2016-02-02)/`).

Newer galleries sometimes have no official number (for example
`jody-naitos-fancy-freest-1`). Those receive a locally assigned number starting
at `2808`, tracked in `custom-gallery-numbers.txt` (which is committed and
maintainable):

```bash
# custom-gallery-numbers.txt
# Locally assigned numbers for galleries without an official number.
2808    jody-naitos-fancy-freest-1
```

So `./zishy.py jody-naitos-fancy-freest-1` produces
`2808-jody-naitos-fancy-freest-1.zip`, `2808-jody-naitos-fancy-freest-1.txt`,
and `2808 Jody Naitos The Fancy Freest 1 (2026-12-02)/`. The site's unpadded
slug is always used for URLs; padding/custom numbers only affect local files.

The session is saved to the cookie file and reused; if the session expires, the
script logs in again automatically.
