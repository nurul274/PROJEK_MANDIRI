"""Membuat grup peran, akun demo, dan perangkat NODE-01 (aman dijalankan berulang)."""
import secrets
from django.contrib.auth.models import Group, User
from django.core.management.base import BaseCommand
from core.ingest import hash_key
from core.models import Perangkat

AKUN = [("admin@roadmon.local", "admin"), ("pengelola@roadmon.local", "pengelola"), ("petugas@roadmon.local", "petugas")]


class Command(BaseCommand):
    def add_arguments(self, p):
        p.add_argument("--password", default="ganti-password-123")
        p.add_argument("--device", default="NODE-01")

    def handle(self, *a, **o):
        for email, role in AKUN:
            g, _ = Group.objects.get_or_create(name=role)
            u, baru = User.objects.get_or_create(username=email, defaults={"email": email})
            if baru:
                u.set_password(o["password"])
                u.is_superuser = u.is_staff = role == "admin"
                u.save()
            u.groups.add(g)
            self.stdout.write(f"akun {email} ({role}) {'dibuat' if baru else 'sudah ada'}")
        if not Perangkat.objects.filter(kode=o["device"]).exists():
            key = secrets.token_urlsafe(24)
            Perangkat.objects.create(kode=o["device"], api_key_hash=hash_key(key))
            self.stdout.write(self.style.WARNING(f"\nPerangkat {o['device']} dibuat.\nAPI KEY (simpan, tidak bisa dilihat lagi): {key}\n"))
        else:
            self.stdout.write(f"perangkat {o['device']} sudah ada")
