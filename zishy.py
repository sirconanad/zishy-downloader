#!/usr/bin/env python3
"""
Zishy Downloader (Python)
Downloads a gallery (zip + page + description + bonus video) from
https://www.zishy.com in the current site layout: galleries are addressed
by slug (/albums/SLUG), the zip lives at /albums/SLUG/download and videos at
/videos/ID/*. Photos are extracted into '<ID> <Title> (<YYYY-MM-DD>)'.

Requires a paid subscription (logs in with ZISHY_EMAIL / ZISHY_PASSWORD).

Usage:
    ./zishy.py 2804
    ./zishy.py 2807-jupiter-stassy-so-much-white
    ./zishy.py /path/to/2804-marie-gaudin-texas-tittlemouse-1.zip
"""

import argparse
import datetime
import html
import os
import re
import sys
import zipfile
from pathlib import Path
from urllib.parse import unquote

from bs4 import BeautifulSoup
from curl_cffi import requests as crequests

BASE = "https://www.zishy.com"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0.0.0 Safari/537.36"
)
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DIR = SCRIPT_DIR
DEFAULT_COOKIE = os.path.join(SCRIPT_DIR, ".zishy_cookies.txt")

VIDEO_RE = re.compile(r"\.(mp4|mov|webm|m4v)(\?[^\s\"'>]*)?$", re.I)
LOGIN_RE = re.compile(r"^/session(/|$)")
LAST_NUMBERED = 2807
CUSTOM_NUMBERS_FILE = os.path.join(SCRIPT_DIR, "custom-gallery-numbers.txt")


def _load_dotenv(path: str) -> dict:
    result = {}
    try:
        for line in Path(path).read_text(errors="replace").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            result[key.strip()] = value.strip().strip("'\"")
    except OSError:
        pass
    return result


DOTENV = _load_dotenv(os.path.join(SCRIPT_DIR, ".env"))


class ZishyError(Exception):
    pass


class Zishy:
    def __init__(self, session_cookie: str, download_dir: str):
        self.session = crequests.Session(impersonate="chrome", timeout=120)
        self.session.headers.update({"User-Agent": USER_AGENT,
                                     "Accept-Language": "en-US,en;q=0.9"})
        self.download_dir = Path(download_dir)
        self.download_dir.mkdir(parents=True, exist_ok=True)
        if session_cookie and Path(session_cookie).exists():
            self._load_cookie_file(session_cookie)

    def _load_cookie_file(self, path: str):
        try:
            for line in Path(path).read_text(errors="replace").splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                parts = line.split("\t")
                if len(parts) < 7:
                    continue
                domain, _include, _path, _secure, _expires, name, value = parts[:7]
                self.session.cookies.set(name, value, domain=domain, path=_path)
        except OSError:
            pass

    def save_cookie_file(self, path: str):
        Path(os.path.dirname(path)).mkdir(parents=True, exist_ok=True)
        lines = ["# Netscape HTTP Cookie File"]
        for cookie in self.session.cookies.jar:
            domain = cookie.domain or "www.zishy.com"
            flag = "TRUE" if domain.startswith(".") else "FALSE"
            secure = "TRUE" if cookie.secure else "FALSE"
            expires = str(int(cookie.expires)) if cookie.expires else "0"
            lines.append(f"{domain}\t{flag}\t{cookie.path}\t{secure}\t{expires}\t{cookie.name}\t{cookie.value}")
        Path(path).write_text("\n".join(lines) + "\n")

    def login(self, email: str, password: str):
        login_page = self.session.get(f"{BASE}/session/new")
        login_page.raise_for_status()
        soup = BeautifulSoup(login_page.text, "lxml")
        token = soup.find("input", attrs={"name": "authenticity_token"})
        if not token:
            raise ZishyError("could not find login form")
        resp = self.session.post(
            f"{BASE}/session",
            data={
                "authenticity_token": token.get("value", ""),
                "email_address": email,
                "password": password,
                "commit": "Sign in",
            },
            allow_redirects=True,
        )
        final_path = resp.url.split("?")[0]
        if LOGIN_RE.search(final_path) or "email_address" in resp.text[:2000]:
            raise ZishyError("login failed: check ZISHY_EMAIL / ZISHY_PASSWORD")

    def ensure_logged_in(self, email: str, password: str):
        probe = self.session.get(f"{BASE}/albums/not-a-real-album/download",
                                 allow_redirects=False)
        loc = probe.headers.get("Location", "")
        if probe.status_code in (301, 302) and "/session" in loc:
            print("* session expired or missing - logging in")
            self.login(email, password)

    def resolve_slug(self, gallery: str) -> str:
        target = int(gallery)
        page = 1
        while page <= 200:
            resp = self.session.get(f"{BASE}/albums",
                                    params={"direction": "desc", "page": page})
            resp.raise_for_status()
            seen = {}
            for m in re.finditer(r'href="/albums/(\d+)-([^"]*?)"', resp.text):
                seen[int(m.group(1))] = f"{m.group(1)}-{m.group(2)}"
            if not seen:
                break
            if target in seen:
                return seen[target]
            if max(seen) < target:
                break
            page += 1
        raise ZishyError(f"gallery {gallery} not found in album listing")

    def download_zip(self, slug: str) -> str:
        print(f"* downloading zip for {slug}")
        resp = self.session.get(f"{BASE}/albums/{slug}/download",
                                headers={"Referer": f"{BASE}/albums/{slug}"},
                                stream=True)
        resp.raise_for_status()
        if "/session" in resp.url:
            raise ZishyError("zip download requires login")
        album = self.local_name(slug)
        dest = self.download_dir / f"{album}.zip"
        tmp = dest.with_suffix(".zip.part")
        with open(tmp, "wb") as fh:
            for chunk in resp.iter_content(chunk_size=1 << 16):
                fh.write(chunk)
        tmp.rename(dest)
        print(f"* saved {dest.name} ({dest.stat().st_size:,} bytes)")
        return album

    def process_zip(self, zip_path: str) -> str:
        path = Path(zip_path)
        if not path.exists():
            raise ZishyError(f"zip not found: {zip_path}")
        stem = path.with_suffix("").name
        stem = re.sub(r"-\d{3,}$", "", stem) or stem
        album = self.local_name(self.site_slug(stem))
        dest = self.download_dir / f"{album}.zip"
        if path.absolute() != dest.absolute():
            if dest.exists():
                path.unlink()
            else:
                os.replace(path, dest)
        return album

    def fetch_album_page(self, album: str) -> str:
        slug = self.site_slug(album)
        print(f"* downloading album page {slug}")
        resp = self.session.get(f"{BASE}/albums/{slug}",
                                headers={"Referer": f"{BASE}/"})
        resp.raise_for_status()
        path = self.download_dir / f"{album}.html"
        path.write_text(resp.text, encoding="utf-8")
        return resp.text

    @staticmethod
    def _extract_intro_stats(soup: BeautifulSoup):
        title = None
        h1 = soup.find("h1")
        if h1:
            title = h1.get_text(strip=True)
        if not title:
            article = soup.find("article", class_="about-page")
            if article:
                title = article.get_text("\n", strip=True).splitlines()[0] if article.get_text(strip=True) else None

        raw_date = None
        time_el = soup.find("time", datetime=True)
        if time_el:
            m = re.match(r"(\d{4})-(\d{2})-(\d{2})", time_el["datetime"])
            if m:
                raw_date = datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if not raw_date:
            m = re.search(r"([A-Z][a-z]{2})\s+(\d{1,2}),\s*(\d{4})", soup.get_text())
            if m:
                month = datetime.datetime.strptime(m.group(1), "%b").month
                raw_date = datetime.date(int(m.group(3)), month, int(m.group(2)))

        desc = soup.find("div", class_="album-description")
        if not desc:
            desc = soup.find("div", id="descrip")
        description = None
        if desc:
            text = desc.get_text("\n", strip=True)
            if text:
                description = text
        return title, raw_date, description

    @staticmethod
    def _video_urls(soup: BeautifulSoup) -> list:
        urls = []
        for tag in soup.find_all("source"):
            if tag.get("src"):
                urls.append(tag.get("src"))
        for tag in soup.find_all(["a", "video"], href=True):
            urls.append(tag.get("href"))
        urls = [u for u in urls if u]
        seen, result = set(), []
        for u in urls:
            path = u.split("?")[0].rstrip("/")
            if ("/uploads/files/" in u or "/videos/" in path + "/"
                    or VIDEO_RE.search(u)):
                abs_url = u if u.startswith("http") else BASE + u
                if abs_url not in seen:
                    seen.add(abs_url)
                    result.append(abs_url)
        return result

    def save_metadata(self, album: str, title, raw_date, description):
        if description:
            (self.download_dir / f"{album}.txt").write_text(description + "\n", encoding="utf-8")

    @staticmethod
    def _album_id(album: str) -> str:
        m = re.match(r"(\d+)-", album)
        return m.group(1) if m else ""

    def _load_custom_numbers(self) -> dict:
        result = {}
        try:
            for line in Path(CUSTOM_NUMBERS_FILE).read_text(errors="replace").splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                parts = line.split()
                if len(parts) >= 2 and parts[0].isdigit():
                    result[parts[1]] = int(parts[0])
        except OSError:
            pass
        return result

    def _save_custom_numbers(self, mapping: dict):
        rows = sorted(mapping.items(), key=lambda kv: kv[1])
        lines = ["# Locally assigned numbers for galleries without an official number."]
        lines += [f"{num}\t{slug}" for slug, num in rows]
        Path(CUSTOM_NUMBERS_FILE).write_text("\n".join(lines) + "\n", encoding="utf-8")

    def local_name(self, slug: str) -> str:
        """Convert a site slug into the on-disk name (zero-padded or custom-numbered)."""
        m = re.match(r"^(\d+)-(.+)$", slug)
        if m:
            return f"{int(m.group(1)):04d}-{m.group(2)}"
        custom = self._load_custom_numbers()
        if slug not in custom:
            num = max([LAST_NUMBERED] + list(custom.values())) + 1
            custom[slug] = num
            self._save_custom_numbers(custom)
            print(f"* assigned local gallery number {num:04d} to {slug}")
        return f"{custom[slug]:04d}-{slug}"

    def site_slug(self, name: str) -> str:
        """Convert an on-disk name back into the site's URL slug."""
        m = re.match(r"^(\d+)-(.+)$", name)
        if not m:
            return name
        num = int(m.group(1))
        if num > LAST_NUMBERED:
            custom = self._load_custom_numbers()
            reverse = {v: k for k, v in custom.items()}
            if num in reverse:
                return reverse[num]
        return f"{num}-{m.group(2)}"

    def extract_zip(self, album: str, title, raw_date) -> str:
        zip_path = self.download_dir / f"{album}.zip"
        album_id = self._album_id(album)
        prefix = f"{album_id} " if album_id else ""
        folder_name = f"{prefix}{html.unescape(title or album)}".strip()
        if raw_date:
            folder_name += f" ({raw_date.isoformat()})"
        target = self.download_dir / folder_name
        if target.exists() and any(target.iterdir()):
            print(f"* target dir already exists, skipping extraction: {target}")
            return str(target)
        print(f"* extracting zip to {folder_name}")
        with zipfile.ZipFile(zip_path) as zf:
            zf.extractall(target)
        return str(target)

    def _filename_from_response(self, resp, fallback: str) -> str:
        cd = resp.headers.get("Content-Disposition", "")
        m = re.search(r'filename\*?=(?:"([^"]+)"|([^;]+))', cd)
        if m:
            return os.path.basename(unquote((m.group(1) or m.group(2)).strip()))
        return os.path.basename(fallback)

    def download_videos(self, album: str, video_urls: list):
        album_id = self._album_id(album) or album
        slug = self.site_slug(album)
        for url in video_urls:
            print(f"* downloading video {url}")
            resp = self.session.get(url, headers={"Referer": f"{BASE}/albums/{slug}"},
                                    stream=True, allow_redirects=True)
            resp.raise_for_status()
            basename = self._filename_from_response(resp, url.split("?")[0])
            dest = self.download_dir / f"{album_id}-{basename}"
            if dest.exists():
                print(f"* video already present, skipping: {dest.name}")
                continue
            with open(dest, "wb") as fh:
                for chunk in resp.iter_content(chunk_size=1 << 16):
                    fh.write(chunk)
            print(f"* saved {dest.name} ({dest.stat().st_size:,} bytes)")


def main():
    ap = argparse.ArgumentParser(description="Zishy gallery downloader")
    ap.add_argument("target", nargs="?",
                    help="gallery number (e.g. 2804), slug/name (e.g. jody-naitos-fancy-freest-1) or path to an existing zip")
    ap.add_argument("--gallery", help="gallery number (e.g. 2804) or slug/name (e.g. jody-naitos-fancy-freest-1)")
    ap.add_argument("--email", default=os.environ.get("ZISHY_EMAIL") or DOTENV.get("ZISHY_EMAIL"),
                    help="zishy account email (default: $ZISHY_EMAIL or .env)")
    ap.add_argument("--password", default=os.environ.get("ZISHY_PASSWORD") or DOTENV.get("ZISHY_PASSWORD"),
                    help="zishy account password (default: $ZISHY_PASSWORD or .env)")
    ap.add_argument("--output_dir", default=DEFAULT_DIR,
                    help=f"download directory (default: directory of this script)")
    ap.add_argument("--cookies", default=DEFAULT_COOKIE,
                    help=f"cookie file path (default: {DEFAULT_COOKIE})")
    ap.add_argument("--no-video", action="store_true", help="skip video download")
    args = ap.parse_args()

    if not args.email or not args.password:
        print("ZISHY_EMAIL / ZISHY_PASSWORD (env, .env or --email/--password) are required",
              file=sys.stderr)
        sys.exit(2)

    target = args.gallery or args.target
    if not target:
        print("provide a gallery (positional or --gallery NUMBER/NAME)", file=sys.stderr)
        sys.exit(2)

    z = Zishy(args.cookies, args.output_dir)
    try:
        z.ensure_logged_in(args.email, args.password)
    except ZishyError as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(1)
    z.save_cookie_file(args.cookies)

    is_zip = Path(target).exists() and zipfile.is_zipfile(target)
    if is_zip:
        album = z.process_zip(target)
    elif re.fullmatch(r"\d+", target):
        album = z.local_name(z.resolve_slug(target))
    else:
        album = z.local_name(target)

    if not is_zip:
        z.download_zip(z.site_slug(album))

    content = z.fetch_album_page(album)
    soup = BeautifulSoup(content, "lxml")
    title, raw_date, description = z._extract_intro_stats(soup)
    z.save_metadata(album, title, raw_date, description)

    folder = z.extract_zip(album, title, raw_date)
    print(f"* album: {title or album}")
    print(f"* date: {raw_date.isoformat() if raw_date else 'unknown'}")
    print(f"* extracted to: {folder}")

    if not args.no_video:
        videos = z._video_urls(soup)
        if videos:
            z.download_videos(album, videos)
        else:
            print("* no video found on this album page")

    print("* done")


if __name__ == "__main__":
    main()
