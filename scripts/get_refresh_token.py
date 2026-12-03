#!/usr/bin/env python3
"""
Ambil REFRESH TOKEN YouTube — jalankan SEKALI di komputer owner sendiri.

Prasyarat:
  pip install google-auth-oauthlib
  File client_secret_*.json dari Google Cloud Console
  (APIs & Services > Credentials > OAuth client ID tipe DESKTOP)

Cara pakai (Windows, di folder tempat file ini + client json berada):
  python get_refresh_token.py client_secret_XXXX.json

Yang terjadi:
  1. Browser terbuka ke halaman login Google resmi.
  2. Login dengan AKUN PEMILIK CHANNEL yang mau live (Hearthkeep).
     Bila channel dikelola Brand Account, pilih channel itu saat diminta.
  3. Setujui akses "YouTube Data API" (scope youtube saja).
  4. Terminal menampilkan CLIENT_ID, CLIENT_SECRET, REFRESH_TOKEN.

PENTING:
  - Ketiga nilai itu adalah KREDENSIAL. Tempel HANYA ke GitHub Secrets
    repo live (YT_CLIENT_ID / YT_CLIENT_SECRET / YT_REFRESH_TOKEN).
  - JANGAN kirim ke chat, email, atau siapa pun — termasuk Muse.
  - Bila app OAuth masih berstatus "Testing", refresh token mati dalam
    7 hari. Publish dulu: Google Cloud Console > APIs & Services >
    OAuth consent screen > PUBLISH APP.
"""
import json
import sys

try:
    from google_auth_oauthlib.flow import InstalledAppFlow
except ImportError:
    sys.exit("Belum terpasang. Jalankan dulu:  pip install google-auth-oauthlib")

SCOPES = ["https://www.googleapis.com/auth/youtube"]


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("Cara pakai: python get_refresh_token.py <path-ke-client_secret.json>")
    path = sys.argv[1]
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    kind = "installed" if "installed" in data else ("web" if "web" in data else None)
    if kind is None:
        sys.exit("File ini bukan OAuth client JSON (tidak ada 'installed'/'web'). "
                 "Unduh JSON dari OAuth client ID, bukan dari Service Account.")
    if kind == "web":
        print("PERINGATAN: client ini tipe WEB, bukan DESKTOP. Flow lokal tetap dicoba, "
              "tapi untuk setup Muse Live disarankan buat OAuth client tipe Desktop.")

    flow = InstalledAppFlow.from_client_secrets_file(path, SCOPES)
    # prompt='consent' + access_type offline MEMASTIKAN refresh token diterbitkan,
    # termasuk saat akun ini pernah memberi izin sebelumnya.
    creds = flow.run_local_server(port=0, prompt="consent", access_type="offline")
    if not creds.refresh_token:
        sys.exit("Refresh token TIDAK diterbitkan. Cabut akses app ini di "
                 "myaccount.google.com > Security > Third-party access, lalu jalankan lagi.")

    out = (f"YT_CLIENT_ID = {creds.client_id}\n"
           f"YT_CLIENT_SECRET = {creds.client_secret}\n"
           f"YT_REFRESH_TOKEN = {creds.refresh_token}\n")
    # Simpan juga ke file lokal agar tidak hilang saat terminal ditutup.
    # File ini KREDENSIAL — jangan dibagikan, hapus setelah masuk GitHub Secrets.
    with open("token-hasil.txt", "w", encoding="utf-8") as f:
        f.write(out)
    print("\n================= SIMPAN KE GITHUB SECRETS =================")
    print(out, end="")
    print("==============================================================")
    print("Hasil juga disimpan ke file: token-hasil.txt (di folder ini).")
    print("Tempel ke: repo GitHub live > Settings > Secrets and variables >")
    print("Actions > New repository secret (satu per satu, nama persis di atas).")
    print("JANGAN kirim nilai-nilai ini lewat chat.")


if __name__ == "__main__":
    main()
