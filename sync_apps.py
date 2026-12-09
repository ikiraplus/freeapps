#!/usr/bin/env python3
import argparse
import base64
import copy
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import threading
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

import domain_translation as domain

try:
    from zoneinfo import ZoneInfo
except Exception:
    ZoneInfo = None

START_APP_NAME = "ريكرام"
BUNDLE_PREFIX = "com.ikiraplus.apps"
LOCAL_TIMEZONE = "Asia/Baghdad"
EMULATOR_CREDIT = "تم الرفع والنشر بواسطة كيرا بلس - @iKiraPlus"


def _unpack(value):
    return base64.b64decode(value[::-1]).decode("utf-8")

SOURCE_FIELD_ORDER = [
    "name",
    "identifier",
    "sourceURL",
    "iconURL",
    "sourceIcon",
    "website",
    "news",
    "apps",
]

APP_FIELD_ORDER = [
    "id",
    "name",
    "bundleIdentifier",
    "bundleId",
    "developerName",
    "iconURL",
    "localizedDescription",
    "category",
    "_kiraSecondaryCategory",
    "recommended",
    "toolVersion",
    "versions",
    "version",
    "versionDate",
    "downloadURL",
    "ipaUrl",
    "size",
    "addedAt",
    "updatedAt",
]

TRACKED_UPDATE_FIELDS = [
    "id",
    "name",
    "bundleIdentifier",
    "bundleId",
    "developerName",
    "version",
    "downloadURL",
    "ipaUrl",
    "iconURL",
    "localizedDescription",
    "size",
    "category",
    "_kiraSecondaryCategory",
    "versions",
    "previousVersions",
    "recommended",
    "toolVersion",
]

FIELDS_TO_DROP = ("note", "icon", "hidden")


def drop_removed_fields(app):
    if isinstance(app, dict):
        for key in FIELDS_TO_DROP:
            app.pop(key, None)
        for key in ("recommended", "toolVersion"):
            if key not in app or is_empty(app.get(key)):
                app.pop(key, None)
    return app

DATE_FIELDS = {"versionDate", "addedAt", "updatedAt"}

DEFAULT_SOURCE_META = {
    "name": "iKiraPlus - IPA Store",
    "identifier": "com.ikiraplus.store",
    "sourceURL": _unpack("=UmcvR3chBXav4Wah12LlNmc192cvA3brN2Yhp2Lt92YuQnblRnbvNmclNXdiVHa0l2ZucXYy9yL6MHc0RHa"),
    "iconURL": "https://ikiraplus-assets.pages.dev/images/kiraplus.png",
    "sourceIcon": "https://ikiraplus-assets.pages.dev/images/kiraplus.png",
    "website": "https://t.me/iKiraPlus",
    "news": [
        {
            "title": "شراء شهادة مدفوعة - @ikira18",
            "identifier": "com.ikiraplus.certpaid",
            "caption": "تتوفر لدينا ميزة شراء شهادات مدفوعة بأنسب سعر",
            "date": "2026-08-22",
            "imageURL": "https://ikiraplus-assets.pages.dev/images/cert-ar.png",
            "url": "https://t.me/ikira18",
        },
        {
            "title": "كيرا بلس",
            "identifier": "com.ikiraplus.card",
            "caption": "قناة كيرا بلس للتطبيقات والشهادات",
            "date": "2026-05-11",
            "imageURL": "https://ikiraplus-assets.pages.dev/images/ikiraplus.jpg",
            "url": "https://t.me/iKiraPlus",
        }
    ],
}

CERTIFICATE_ID_NEEDLES = (
    "shahada-free",
    "shahadda-free",
    "shahada",
    "shahadda",
)
CERTIFICATE_NAME_NEEDLES = (
    "شهاده مجاني",
    "شهاده",
)


def today_string():
    if ZoneInfo is not None:
        try:
            return datetime.now(ZoneInfo(LOCAL_TIMEZONE)).strftime("%Y-%m-%d")
        except Exception:
            pass
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def clean_text(value):
    if value is None:
        return ""
    text = str(value)
    text = re.sub(r"[\u200b\u200c\u200d\ufeff\u2060]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text



PUBLIC_ASSET_BASE_URL = "https://ikiraplus-assets.pages.dev/images/"
PRIVATE_IPASTORE_IMAGE_PREFIXES = (
    "https://raw.githubusercontent.com/ikiraplus/ipastore/main/images/",
    "https://raw.githubusercontent.com/ikiraplus/ipastore/refs/heads/main/images/",
    "https://github.com/ikiraplus/ipastore/raw/main/images/",
    "https://github.com/ikiraplus/ipastore/raw/refs/heads/main/images/",
)

def publicize_ipastore_image_url(value):
    text = clean_text(value)
    if not text:
        return text
    for prefix in PRIVATE_IPASTORE_IMAGE_PREFIXES:
        if text.startswith(prefix):
            return PUBLIC_ASSET_BASE_URL + text[len(prefix):].lstrip("/")
    return text

def clean_text_keep_lines(value):

    if value is None:
        return ""
    text = str(value)
    text = re.sub(r"[\u200b\u200c\u200d\ufeff\u2060]", "", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def normalize_arabic(value):
    text = clean_text(value)
    text = re.sub(r"[\u064b-\u065f\u0670\u0640]", "", text)
    text = text.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
    text = text.replace("ى", "ي")
    text = text.replace("ة", "ه")
    return text.casefold()


def is_emulator_game_category(value):
    return normalize_arabic(value) == "العاب محاكيات"


def split_emulator_credit(value):
    """Separate the exact credit line from a description (including repeats)."""
    body = "" if value is None else str(value).rstrip()
    credited = False
    while body == EMULATOR_CREDIT or body.endswith("\n" + EMULATOR_CREDIT):
        body = body[:-len(EMULATOR_CREDIT)].rstrip()
        credited = True
    return body, credited


def append_emulator_credit(value):
    body, _ = split_emulator_credit(None if is_empty(value) else value)
    return f"{body}\n\n{EMULATOR_CREDIT}" if body else EMULATOR_CREDIT


def normalize_export_category(value):
    """Keep emulator games in the existing Games category of public IPA catalogs.

    The source jom.json keeps its more specific category unchanged.
    normalize_arabic handles both ألعاب محاكيات and العاب محاكيات.
    """
    category = clean_text(value)
    if is_emulator_game_category(category):
        return "ألعاب"
    return category


def is_empty(value):
    if value is None:
        return True
    if isinstance(value, str) and value.strip().lower() in {"", "null", "none", "nan"}:
        return True
    return False


def first_non_empty(*values):
    for value in values:
        if not is_empty(value):
            return value
    return None


def is_certificate_app(app):
    if not isinstance(app, dict):
        return False

    name_key = normalize_arabic(app.get("name"))
    id_key = clean_text(app.get("id")).casefold()
    bundle_key = clean_text(app.get("bundleIdentifier") or app.get("bundleId")).casefold()
    url_key = clean_text(app.get("downloadURL") or app.get("ipaUrl")).casefold()
    blob = f"{id_key} {bundle_key} {url_key}"

    if any(needle in name_key for needle in CERTIFICATE_NAME_NEEDLES):
        return True
    if any(needle in blob for needle in CERTIFICATE_ID_NEEDLES):
        return True
    return False


def size_to_bytes(size):
    if size is None:
        return 0
    if isinstance(size, bool):
        return int(size)
    if isinstance(size, int):
        return size
    if isinstance(size, float):
        return int(size)

    text = str(size).strip().lower().replace(",", "")
    if not text:
        return 0
    if text.isdigit():
        return int(text)

    match = re.search(r"(\d+(?:\.\d+)?)", text)
    if not match:
        return 0

    value = float(match.group(1))
    if any(unit in text for unit in ["gb", "gib", "جيجا", "غيغا"]):
        return int(value * 1024 * 1024 * 1024)
    if any(unit in text for unit in ["mb", "mib", "ميجا", "ميكا", "مب"]):
        return int(value * 1024 * 1024)
    if any(unit in text for unit in ["kb", "kib", "كيلو", "كب"]):
        return int(value * 1024)
    return int(value)


def normalize_version_date(value):
    value = first_non_empty(value)
    if value is None:
        return None
    text = str(value).strip()
    if "T" in text:
        text = text.split("T", 1)[0].strip()
    return text or None


def build_versions(app):
    versions = []

    current_version = clean_text(app.get("version"))
    current_url = first_non_empty(app.get("downloadURL"), app.get("ipaUrl"))
    current_date = normalize_version_date(
        first_non_empty(app.get("versionDate"), app.get("updatedAt"), app.get("addedAt"))
    )
    current_size = size_to_bytes(app.get("size"))

    if current_version and not is_empty(current_url):
        current = {
            "version": current_version,
            "downloadURL": clean_text(current_url),
        }
        if current_date:
            current["date"] = current_date
        if current_size > 0:
            current["size"] = current_size
        versions.append(current)

    previous = app.get("previousVersions")
    if isinstance(previous, list):
        for old in previous:
            if len(versions) >= 2:
                break
            if not isinstance(old, dict):
                continue

            old_version = clean_text(old.get("version"))
            old_url = first_non_empty(old.get("downloadURL"), old.get("ipaUrl"))
            if not old_version or is_empty(old_url):
                continue
            if any(clean_text(v.get("version")) == old_version for v in versions):
                continue

            item = {
                "version": old_version,
                "downloadURL": clean_text(old_url),
            }
            old_date = normalize_version_date(
                first_non_empty(old.get("date"), old.get("versionDate"), old.get("updatedAt"), old.get("addedAt"))
            )
            old_size = size_to_bytes(old.get("size"))
            if old_date:
                item["date"] = old_date
            if old_size > 0:
                item["size"] = old_size
            versions.append(item)

    return versions[:2]


def slugify(text):
    text = clean_text(text).casefold()
    ascii_text = text.encode("ascii", "ignore").decode("ascii")
    ascii_text = ascii_text.replace("'", "")
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text).strip("-")
    slug = re.sub(r"-+", "-", slug)
    return slug[:42].strip("-") or "app"


def stable_hash(*parts):
    raw = "|".join(clean_text(part) for part in parts if not is_empty(part))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]


def make_bundle(app, used_bundles, fallback_bundle=None):
    """
    Bundle rules:
    1. If the source explicitly provides bundleIdentifier/bundleId, use it
       exactly as provided. Duplicate bundle IDs are allowed.
    2. If the source has no bundle, keep the existing target bundle exactly,
       even if another app already uses the same bundle.
    3. Generate a bundle only when neither source nor target has one.
    """
    source_bundle = first_non_empty(
        app.get("bundleIdentifier"),
        app.get("bundleId"),
    )
    if not is_empty(source_bundle):
        return clean_text(source_bundle)

    fallback = clean_text(fallback_bundle)
    if fallback:
        return fallback

    base = (
        f"{BUNDLE_PREFIX}."
        f"{slugify(first_non_empty(app.get('name'), app.get('id'), 'app'))}."
        f"{stable_hash(app.get('id'), app.get('name'))}"
    )
    candidate = base
    counter = 2
    while candidate.casefold() in used_bundles:
        candidate = f"{base}.{counter}"
        counter += 1

    used_bundles.add(candidate.casefold())
    return candidate


def order_dict(data, preferred_order):
    ordered = {key: data[key] for key in preferred_order if key in data}
    for key, value in data.items():
        if key not in ordered:
            ordered[key] = value
    return ordered


def load_json_file(path, *, required=True):
    if not os.path.exists(path):
        if required:
            raise FileNotFoundError(path)
        return None
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object")
    if not isinstance(data.get("apps"), list):
        raise ValueError(f"{path} must contain an apps array")
    return data


def get_apps(source):
    if not isinstance(source, dict):
        return []
    return [app for app in source.get("apps", []) if isinstance(app, dict)]


def find_start_index(apps):
    target = normalize_arabic(START_APP_NAME)
    for index, app in enumerate(apps):
        if normalize_arabic(app.get("name")) == target:
            return index
    names_preview = [clean_text(app.get("name")) for app in apps[:30]]
    raise ValueError(f"Start app '{START_APP_NAME}' was not found. First apps: {names_preview}")


def make_unique_id(app, used_ids):
    """
    Some source apps reuse the same underlying "id" for multiple distinct
    mods (e.g. ريكرام/بيكرام both ship as com.burbn.instagram, YouTube Kace
    reuses com.google.ios.youtube). The output format requires every app's
    "id" to be unique, so disambiguate collisions deterministically (based on
    id+name) instead of dropping the later app entirely.
    """
    base = first_non_empty(app.get("id"))
    if is_empty(base):
        return app.get("id")

    base = clean_text(base)
    key = base.casefold()
    if key not in used_ids:
        used_ids.add(key)
        return base

    candidate = f"{base}-{stable_hash(app.get('id'), app.get('name'))}"
    used_ids.add(candidate.casefold())
    return candidate


def normalize_app(app, used_bundles, fallback_bundle=None, used_ids=None):
    fixed = copy.deepcopy(app)
    # Check JOM's original category before it is mapped to the public Games category.
    is_emulator_game = is_emulator_game_category(fixed.get("category"))
    if is_emulator_game:
        fixed["_kiraSecondaryCategory"] = "ألعاب محاكيات"
    else:
        fixed.pop("_kiraSecondaryCategory", None)

    if "name" in fixed:
        fixed["name"] = clean_text(fixed.get("name"))
    if "category" in fixed:
        fixed["category"] = normalize_export_category(fixed.get("category"))

    fixed["size"] = size_to_bytes(fixed.get("size"))
    fixed["versionDate"] = normalize_version_date(
        first_non_empty(fixed.get("versionDate"), fixed.get("updatedAt"), fixed.get("addedAt"))
    )
    if "addedAt" in fixed:
        fixed["addedAt"] = normalize_version_date(fixed.get("addedAt"))
    if "updatedAt" in fixed:
        fixed["updatedAt"] = normalize_version_date(fixed.get("updatedAt"))

    if is_empty(fixed.get("downloadURL")) and not is_empty(fixed.get("ipaUrl")):
        fixed["downloadURL"] = fixed.get("ipaUrl")
    if is_empty(fixed.get("ipaUrl")) and not is_empty(fixed.get("downloadURL")):
        fixed["ipaUrl"] = fixed.get("downloadURL")
    if is_empty(fixed.get("iconURL")) and not is_empty(fixed.get("icon")):
        fixed["iconURL"] = fixed.get("icon")
    if is_empty(fixed.get("icon")) and not is_empty(fixed.get("iconURL")):
        fixed["icon"] = fixed.get("iconURL")
    if not is_empty(fixed.get("iconURL")):
        fixed["iconURL"] = publicize_ipastore_image_url(fixed.get("iconURL"))
        fixed["icon"] = fixed.get("iconURL")
    if is_empty(fixed.get("localizedDescription")) and not is_empty(fixed.get("note")):
        fixed["localizedDescription"] = fixed.get("note")
    if is_emulator_game:
        fixed["localizedDescription"] = append_emulator_credit(fixed.get("localizedDescription"))

    fixed["versions"] = build_versions(fixed)
    fixed.pop("previousVersions", None)

    fixed["bundleIdentifier"] = make_bundle(fixed, used_bundles, fallback_bundle=fallback_bundle)
    if used_ids is not None:
        fixed["id"] = make_unique_id(fixed, used_ids)
    drop_removed_fields(fixed)
    return order_dict(fixed, APP_FIELD_ORDER)


def strong_identity_keys(app, include_url=True):

    if not isinstance(app, dict):
        return []

    keys = []
    app_id = first_non_empty(app.get("id"))
    bundle = first_non_empty(app.get("bundleIdentifier"), app.get("bundleId"))
    url = first_non_empty(app.get("downloadURL"), app.get("ipaUrl"))
    name_norm = normalize_arabic(app.get("name"))

    if not is_empty(app_id):
        # Some source apps reuse the same underlying "id" (e.g. the original
        # app's bundle id) for multiple distinct mods (e.g. ريكرام/بيكرام both
        # use com.burbn.instagram, YouTube Kace reuses com.google.ios.youtube).
        # Combine id with the (normalized) name so these are treated as
        # separate identities instead of being collapsed into one.
        keys.append(f"id:{clean_text(app_id).casefold()}:{name_norm}")
    if not is_empty(bundle):
        # Same problem applies to bundleId/bundleIdentifier: jom.json sets it
        # to the *original* app's bundle id for every mod of that app, so it
        # is shared across otherwise-distinct apps (e.g. all Instagram mods
        # carry bundleId com.burbn.instagram). Disambiguate with the name too.
        keys.append(f"bundle:{clean_text(bundle).casefold()}:{name_norm}")
    if include_url and not is_empty(url):
        keys.append(f"url:{clean_text(url).casefold()}")

    return list(dict.fromkeys(keys))


def name_identity_key(app):
    if not isinstance(app, dict):
        return None
    name = normalize_arabic(app.get("name"))
    return f"name:{name}" if name else None


def source_record_identity(app):

    keys = strong_identity_keys(app, include_url=True)
    for prefix in ("id:", "bundle:", "url:"):
        for key in keys:
            if key.startswith(prefix):
                return key
    return name_identity_key(app)


def build_target_lookup(target_apps):
    strong_lookup = {}
    duplicate_keys = []
    name_candidates = {}

    for index, app in enumerate(target_apps):
        if is_certificate_app(app):
            continue

        for key in strong_identity_keys(app, include_url=True):
            if key in strong_lookup:
                duplicate_keys.append(key)
            else:
                strong_lookup[key] = index

        name_key = name_identity_key(app)
        if name_key:
            name_candidates.setdefault(name_key, []).append(index)

    unique_name_lookup = {
        key: indexes[0]
        for key, indexes in name_candidates.items()
        if len(indexes) == 1
    }

    return {
        "strong": strong_lookup,
        "unique_names": unique_name_lookup,
    }, duplicate_keys


def find_matching_target_index(raw_app, fixed_app, target_lookup):
    strong_lookup = target_lookup.get("strong", {}) if isinstance(target_lookup, dict) else {}
    unique_name_lookup = target_lookup.get("unique_names", {}) if isinstance(target_lookup, dict) else {}

    keys = []
    keys.extend(strong_identity_keys(raw_app, include_url=True))
    keys.extend(strong_identity_keys(fixed_app, include_url=True))

    for key in dict.fromkeys(keys):
        if key in strong_lookup:
            return strong_lookup[key]

    for app in (raw_app, fixed_app):
        name_key = name_identity_key(app)
        if name_key and name_key in unique_name_lookup:
            return unique_name_lookup[name_key]

    return None

def compare_value(key, value):
    if key == "size":
        return size_to_bytes(value)
    if isinstance(value, str):
        return clean_text(value)
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True, ensure_ascii=False)
    return value


def changed_field_names(old_app, new_app):
    changed = []
    for key in TRACKED_UPDATE_FIELDS:
        old_exists = key in old_app and not is_empty(old_app.get(key))
        new_exists = key in new_app and not is_empty(new_app.get(key))
        old_value = compare_value(key, old_app.get(key)) if old_exists else None
        new_value = compare_value(key, new_app.get(key)) if new_exists else None
        if old_exists != new_exists or old_value != new_value:
            changed.append(key)
    return changed


def latest_version_entry(app):
    versions = app.get("versions") if isinstance(app, dict) else None
    if isinstance(versions, list) and versions and isinstance(versions[0], dict):
        return versions[0]
    return {}


def release_signature(app):
    """Only the effective current version and download URL identify a release."""
    if not isinstance(app, dict):
        return ("", "")
    latest = latest_version_entry(app)
    return (
        clean_text(first_non_empty(app.get("version"), latest.get("version"))),
        clean_text(first_non_empty(
            app.get("downloadURL"), app.get("ipaUrl"),
            latest.get("downloadURL"), latest.get("ipaUrl")
        )),
    )


def version_item_key(item):
    if not isinstance(item, dict):
        return None
    version = clean_text(item.get("version"))
    url = clean_text(first_non_empty(item.get("downloadURL"), item.get("ipaUrl")))
    if not version and not url:
        return None
    return (version, url)


def preserve_version_dates(old_app, new_app, release_changed, today):
    old_versions = old_app.get("versions") if isinstance(old_app, dict) else None
    new_versions = new_app.get("versions") if isinstance(new_app, dict) else None
    if not isinstance(new_versions, list):
        return

    old_dates = {}
    if isinstance(old_versions, list):
        for item in old_versions:
            key = version_item_key(item)
            if key is not None and isinstance(item, dict) and "date" in item:
                old_dates[key] = item.get("date")

    # Keep the existing current-release date even if only its version or URL
    # changes. Incoming jom.json dates must not override it in those cases.
    previous_current = latest_version_entry(old_app)
    previous_current_date = normalize_version_date(first_non_empty(
        previous_current.get("date"),
        old_app.get("versionDate") if isinstance(old_app, dict) else None,
        old_app.get("updatedAt") if isinstance(old_app, dict) else None,
        old_app.get("addedAt") if isinstance(old_app, dict) else None,
    ))

    for index, item in enumerate(new_versions):
        if not isinstance(item, dict):
            continue
        key = version_item_key(item)
        if index == 0:
            if release_changed:
                item["date"] = today
            elif previous_current_date:
                item["date"] = previous_current_date
            else:
                item.pop("date", None)
        elif key in old_dates:
            if old_dates[key] is None:
                item.pop("date", None)
            else:
                item["date"] = old_dates[key]


def merge_existing_app(existing_app, incoming_app, today):
    updated = copy.deepcopy(existing_app)
    original_dates = {key: updated.get(key) for key in DATE_FIELDS if key in updated}

    for key in TRACKED_UPDATE_FIELDS:
        if key in updated and key not in incoming_app:
            updated.pop(key, None)

    for key, value in incoming_app.items():
        if key in DATE_FIELDS:
            continue
        updated[key] = copy.deepcopy(value)

    changed = changed_field_names(existing_app, updated)
    old_version, old_url = release_signature(existing_app)
    new_version, new_url = release_signature(updated)
    release_changed = old_version != new_version and old_url != new_url

    for key in DATE_FIELDS:
        updated.pop(key, None)
        if key in original_dates:
            updated[key] = original_dates[key]

    if release_changed:
        updated["versionDate"] = today
        updated["updatedAt"] = today

    preserve_version_dates(existing_app, updated, release_changed, today)
    drop_removed_fields(updated)
    return order_dict(updated, APP_FIELD_ORDER), changed


def new_app_with_dates(incoming_app, today):
    fixed = copy.deepcopy(incoming_app)
    fixed["versionDate"] = today
    fixed["addedAt"] = today
    fixed["updatedAt"] = today
    return order_dict(fixed, APP_FIELD_ORDER)


def prepare_source_records(jom_source, target_apps):
    jom_apps = get_apps(jom_source)
    start_index = find_start_index(jom_apps)
    ignored_before_start = jom_apps[:start_index]
    target_lookup, duplicate_target_keys = build_target_lookup(target_apps)

    used_bundles = set()
    used_ids = set()
    seen_source_keys = set()
    source_records = []
    skipped_certificates = []
    skipped_hidden = []
    skipped_source_duplicates = []
    target_match_collisions = []

    for source_index, raw_app in enumerate(jom_apps[start_index:], start=start_index):
        # Hidden source apps must never be exported; unmatched old entries are removed below.
        if raw_app.get("hidden") is True:
            skipped_hidden.append(clean_text(raw_app.get("name") or raw_app.get("id")))
            continue

        if is_certificate_app(raw_app):
            skipped_certificates.append(clean_text(raw_app.get("name") or raw_app.get("id")))
            continue

        preliminary_match = find_matching_target_index(raw_app, {}, target_lookup)
        fallback_bundle = None
        if preliminary_match is not None and preliminary_match < len(target_apps):
            fallback_bundle = first_non_empty(
                target_apps[preliminary_match].get("bundleIdentifier"),
                target_apps[preliminary_match].get("bundleId"),
            )

        fixed_app = normalize_app(raw_app, used_bundles, fallback_bundle=fallback_bundle, used_ids=used_ids)
        if is_certificate_app(fixed_app):
            skipped_certificates.append(clean_text(fixed_app.get("name") or fixed_app.get("id")))
            continue

        match_index = find_matching_target_index(raw_app, fixed_app, target_lookup)
        record_key = source_record_identity(raw_app) or source_record_identity(fixed_app)

        if record_key and record_key in seen_source_keys:
            skipped_source_duplicates.append(clean_text(fixed_app.get("name") or fixed_app.get("id")))
            continue
        if record_key:
            seen_source_keys.add(record_key)

        source_records.append(
            {
                "source_index": source_index,
                "raw": raw_app,
                "fixed": fixed_app,
                "match_index": match_index,
                "keys": [record_key] if record_key else [],
            }
        )

    matched_by_target_index = {}
    unique_source_records = []
    for record in source_records:
        match_index = record["match_index"]
        if match_index is not None:
            if match_index in matched_by_target_index:
                target_match_collisions.append(clean_text(record["fixed"].get("name") or record["fixed"].get("id")))
                record["match_index"] = None
            else:
                matched_by_target_index[match_index] = record
        unique_source_records.append(record)

    report = {
        "ignored_before_start": ignored_before_start,
        "skipped_certificates": skipped_certificates,
        "skipped_hidden": skipped_hidden,
        "skipped_source_duplicates": skipped_source_duplicates,
        "duplicate_target_keys": duplicate_target_keys,
        "target_match_collisions": target_match_collisions,
    }
    return unique_source_records, matched_by_target_index, report


def build_source_metadata(jom_source, target_source=None):
    clean_source = {}

    if isinstance(target_source, dict):
        for key, value in target_source.items():
            if key != "apps":
                clean_source[key] = copy.deepcopy(value)

    for key, value in jom_source.items():
        if key != "apps" and key not in clean_source:
            clean_source[key] = copy.deepcopy(value)

    for key, value in DEFAULT_SOURCE_META.items():
        if key not in clean_source:
            clean_source[key] = copy.deepcopy(value)

    clean_source.setdefault("name", DEFAULT_SOURCE_META["name"])
    clean_source.setdefault("identifier", DEFAULT_SOURCE_META["identifier"])
    clean_source.setdefault("sourceURL", DEFAULT_SOURCE_META["sourceURL"])
    clean_source.setdefault("iconURL", DEFAULT_SOURCE_META["iconURL"])
    clean_source.setdefault("sourceIcon", clean_source.get("iconURL", DEFAULT_SOURCE_META["sourceIcon"]))
    clean_source.setdefault("website", DEFAULT_SOURCE_META["website"])
    clean_source["news"] = copy.deepcopy(DEFAULT_SOURCE_META["news"])

    return clean_source


def build_source_from_regram(jom_source, target_source=None, today=None):
    today = today or today_string()
    target_apps = get_apps(target_source)
    source_records, matched_by_target_index, report = prepare_source_records(jom_source, target_apps)

    output_apps = []
    used_record_ids = set()
    changed_apps = []
    unchanged_apps = []
    new_apps = []
    removed_apps = []

    # IMPORTANT:
    # The source order is authoritative. This guarantees that the first
    # output app is the first eligible app from jom.json (currently ريكرام),
    # instead of preserving an old target order such as Snapchat root first.
    for record in source_records:
        match_index = record["match_index"]

        if match_index is not None and match_index < len(target_apps):
            existing_app = target_apps[match_index]
            merged_app, changed_fields = merge_existing_app(
                existing_app,
                record["fixed"],
                today,
            )
            output_apps.append(merged_app)
            used_record_ids.add(id(record))

            if changed_fields:
                changed_apps.append(
                    {
                        "name": clean_text(merged_app.get("name") or merged_app.get("id")),
                        "fields": changed_fields,
                    }
                )
            else:
                unchanged_apps.append(
                    clean_text(merged_app.get("name") or merged_app.get("id"))
                )
        else:
            app = new_app_with_dates(record["fixed"], today)
            output_apps.append(app)
            new_apps.append(clean_text(app.get("name") or app.get("id")))

    # Anything in the old target that was not matched by the source is
    # removed, which preserves the existing sync behavior.
    matched_target_indexes = set(matched_by_target_index.keys())
    for target_index, existing_app in enumerate(target_apps):
        if target_index in matched_target_indexes:
            continue
        removed_apps.append(
            clean_text(existing_app.get("name") or existing_app.get("id"))
        )

    for app in output_apps:
        drop_removed_fields(app)

    clean_source = build_source_metadata(jom_source, target_source)
    clean_source["apps"] = output_apps

    report.update(
        {
            "today": today,
            "changed_apps": changed_apps,
            "unchanged_apps": unchanged_apps,
            "new_apps": new_apps,
            "removed_apps": removed_apps,
            "source_records": source_records,
        }
    )
    return order_dict(clean_source, SOURCE_FIELD_ORDER), report


def validate_output(output_source, source_records, ignored_before_start):
    output_apps = [app for app in output_source.get("apps", []) if isinstance(app, dict)]
    expected_names = [clean_text(record["fixed"].get("name")) for record in source_records]
    output_names = [clean_text(app.get("name")) for app in output_apps]

    if not output_apps:
        raise ValueError("Output has no apps")

    for app, record in zip(output_apps, source_records):
        expected = record["fixed"].get("_kiraSecondaryCategory")
        if app.get("_kiraSecondaryCategory") != expected:
            raise ValueError(f"Secondary category mismatch: {app.get('name')}")
        if expected == "ألعاب محاكيات" and app.get("category") != "ألعاب":
            raise ValueError(f"Invalid emulator game category: {app.get('name')}")

    first_name = output_apps[0].get("name")
    if normalize_arabic(first_name) != normalize_arabic(START_APP_NAME):
        raise ValueError(f"First app must be '{START_APP_NAME}', got '{first_name}'")

    if Counter(output_names) != Counter(expected_names):
        missing = list((Counter(expected_names) - Counter(output_names)).elements())[:20]
        extra = list((Counter(output_names) - Counter(expected_names)).elements())[:20]
        raise ValueError(f"Output app set does not match source apps. Missing: {missing}. Extra: {extra}")

    certificate_apps = [clean_text(app.get("name") or app.get("id")) for app in output_apps if is_certificate_app(app)]
    if certificate_apps:
        raise ValueError(f"Certificate apps leaked into output: {certificate_apps[:20]}")

    ignored_names = {clean_text(app.get("name")) for app in ignored_before_start if clean_text(app.get("name"))}
    leaked_before_start = [name for name in output_names if name in ignored_names]
    if leaked_before_start:
        raise ValueError(f"Apps before ريكرام leaked into output: {leaked_before_start[:20]}")

    empty_dates = [app.get("name") for app in output_apps if is_empty(app.get("versionDate"))]
    if empty_dates:
        raise ValueError(f"Empty versionDate values found: {empty_dates[:20]}")

    bad_sizes = [app.get("name") for app in output_apps if not isinstance(app.get("size"), int)]
    if bad_sizes:
        raise ValueError(f"Size must be int bytes for: {bad_sizes[:20]}")

    missing_bundles = [app.get("name") for app in output_apps if is_empty(app.get("bundleIdentifier"))]
    if missing_bundles:
        raise ValueError(f"Missing bundleIdentifier values: {missing_bundles[:20]}")

    id_counts = Counter(clean_text(app.get("id")).casefold() for app in output_apps if not is_empty(app.get("id")))
    duplicate_ids = [app_id for app_id, count in id_counts.items() if count > 1]
    if duplicate_ids:
        raise ValueError(f"Duplicate id values: {duplicate_ids[:20]}")


    bad_versions = []
    for app in output_apps:
        versions = app.get("versions")
        name = clean_text(app.get("name") or app.get("id"))
        if not isinstance(versions, list) or not versions or len(versions) > 2:
            bad_versions.append(f"{name}: invalid versions count")
            continue
        if clean_text(versions[0].get("version")) != clean_text(app.get("version")):
            bad_versions.append(f"{name}: latest version mismatch")
            continue
        current_url = clean_text(first_non_empty(app.get("downloadURL"), app.get("ipaUrl")))
        if clean_text(versions[0].get("downloadURL")) != current_url:
            bad_versions.append(f"{name}: latest downloadURL mismatch")
            continue
        seen_versions = set()
        for item in versions:
            if not isinstance(item, dict) or is_empty(item.get("version")) or is_empty(item.get("downloadURL")):
                bad_versions.append(f"{name}: incomplete version entry")
                break
            version_key = clean_text(item.get("version")).casefold()
            if version_key in seen_versions:
                bad_versions.append(f"{name}: duplicate version {item.get('version')}")
                break
            seen_versions.add(version_key)

    if bad_versions:
        raise ValueError(f"Invalid versions data: {bad_versions[:20]}")


def hard_write_json(path, data):
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)

    try:
        if os.path.exists(path):
            os.chmod(path, 0o666)
    except FileNotFoundError:
        pass

    tmp_path = f"{path}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")

    os.replace(tmp_path, path)


def print_report(path, report, apps_count):
    print("✅ SMART SYNC OK")
    print(f"✅ target synced: {path}")
    print(f"✅ today date used for changed/new apps: {report['today']}")
    print(f"✅ ignored before ريكرام: {len(report['ignored_before_start'])}")
    for app in report["ignored_before_start"][:20]:
        print(f"   - ignored: {clean_text(app.get('name') or app.get('id'))}")

    print(f"✅ changed apps refreshed to today: {len(report['changed_apps'])}")
    for item in report["changed_apps"][:30]:
        print(f"   - updated: {item['name']} | fields: {', '.join(item['fields'])}")

    print(f"✅ new apps added: {len(report['new_apps'])}")
    for name in report["new_apps"][:30]:
        print(f"   - new: {name}")

    print(f"✅ removed apps not in source / duplicates / certificates / hidden: {len(report['removed_apps'])}")
    for name in report["removed_apps"][:30]:
        print(f"   - removed: {name}")

    print(f"✅ unchanged apps kept with same dates: {len(report['unchanged_apps'])}")
    print(f"✅ skipped certificate apps after ريكرام: {len(report['skipped_certificates'])}")
    for name in report["skipped_certificates"][:20]:
        print(f"   - skipped certificate: {name}")

    print(f"✅ skipped hidden apps: {len(report['skipped_hidden'])}")
    for name in report["skipped_hidden"][:20]:
        print(f"   - skipped hidden: {name}")

    print(f"✅ skipped duplicate source apps: {len(report['skipped_source_duplicates'])}")
    for name in report["skipped_source_duplicates"][:20]:
        print(f"   - skipped duplicate: {name}")

    if report["duplicate_target_keys"]:
        print(f"⚠️ duplicate keys found in old target and safely collapsed: {len(report['duplicate_target_keys'])}")
    if report["target_match_collisions"]:
        print(f"⚠️ target match collisions kept as separate apps: {len(report['target_match_collisions'])}")

    print(f"✅ apps written: {apps_count}")
    print("✅ apps follow source jom.json order (starting at ريكرام)")
    print("✅ versionDate/updatedAt change only when both version and download URL change")
    print("✅ no شهادة مجانية apps in output")
    print("✅ size is bytes/int")
    print("✅ versionDate is never empty")
    print("✅ bundleIdentifier: source value wins; duplicate bundle IDs are allowed")


GOOGLE_TRANSLATE_URL = "https://translate.googleapis.com/translate_a/single"
MYMEMORY_TRANSLATE_URL = "https://api.mymemory.translated.net/get"
MYMEMORY_EMAIL = os.getenv("MYMEMORY_EMAIL", "").strip()

# Keep the shared public translation endpoints below their burst limits, including
# when an older workflow rerun still supplies the previous (higher) environment.
TRANSLATE_MAX_REQUESTS_PER_MINUTE = max(1, min(18, int(os.getenv("TRANSLATE_MAX_RPM", "18"))))


class _SlidingWindowRateLimiter:


    def __init__(self, max_calls, period=60.0):
        self.max_calls = max_calls
        self.period = period
        self._lock = threading.Lock()
        self._timestamps = deque()

    def acquire(self):
        while True:
            with self._lock:
                now = time.monotonic()
                while self._timestamps and now - self._timestamps[0] >= self.period:
                    self._timestamps.popleft()

                if len(self._timestamps) < self.max_calls:
                    self._timestamps.append(now)
                    return

                wait_time = self.period - (now - self._timestamps[0])

            if wait_time > 0:
                time.sleep(wait_time)


_translate_rate_limiter = _SlidingWindowRateLimiter(TRANSLATE_MAX_REQUESTS_PER_MINUTE)


GLOSSARY = {
    # App/mod terminology — protected before machine translation so it is not translated literally.
    "مميزات التطبيق": "App features",
    "مميزات اللعبة": "Game features",
    "مميزات الهاك": "Mod features",
    "طريقة التفعيل": "Activation",
    "طريقة التثبيت": "Installation",
    "لتفعيل المميزات": "To enable the features",
    "تم فتح جميع المميزات وعضوية الـVip": "All features and VIP membership unlocked",
    "تم فتح جميع المميزات وعضوية الـVIP": "All features and VIP membership unlocked",
    "تم فتح جميع المميزات": "All features unlocked",
    "تم فتح جميع ميزاتها": "All features unlocked",
    "فتح جميع المميزات": "All features unlocked",
    "فتح جميع ميزات البريميوم": "All Premium features unlocked",
    "فتح جميع مميزات البريميوم": "All Premium features unlocked",
    "فتح جميع ميزات الاشتراك": "All subscription features unlocked",
    "فتح جميع المشتريات والمحتويات داخل اللعبة": "All in-game purchases and content unlocked",
    "المشتريات داخل اللعبة مجاناً": "Free in-app purchases",
    "المشتريات داخل اللعبة مجانا": "Free in-app purchases",
    "مشتريات داخل التطبيق مجاناً": "Free in-app purchases",
    "مشتريات داخل التطبيق مجانا": "Free in-app purchases",
    "مشتريات داخلية مجانية": "Free in-app purchases",
    "الشراء الوهمي": "Fake IAP",
    "تفعيل الشراء الوهمي": "Fake IAP enabled",
    "إزالة جميع الإعلانات المزعجة": "All ads removed",
    "ازالة جميع الاعلانات المزعجة": "All ads removed",
    "إزالة الإعلانات": "Ads removed",
    "ازالة الاعلانات": "Ads removed",
    "بدون إعلانات": "Ad-free",
    "بدون اعلانات": "Ad-free",
    "المحتوى الدعائي": "sponsored content",
    "وضع عدم الموت": "God Mode",
    "عدم الموت": "God Mode",
    "قتل بضربة واحدة": "One-hit kill",
    "القضاء على الأهداف بضربة واحدة": "One-hit kill",
    "القتل الفوري": "Instant kill",
    "قتل تلقائي": "Auto kill",
    "تصويب تلقائي": "Aimbot",
    "Aim Bot": "Aimbot",
    "رؤية عبر الجدران": "Wallhack",
    "إزالة ارتداد السلاح": "No recoil",
    "ازالة ارتداد السلاح": "No recoil",
    "إزالة تشتّت الرصاص": "No bullet spread",
    "إزالة تشتت الرصاص": "No bullet spread",
    "انعدام التشتت": "No bullet spread",
    "مود المنيو": "Mod Menu",
    "قائمة المود": "Mod Menu",
    "قائمة مود": "Mod Menu",
    "Anti-Cheat": "Anti-Cheat",
    "تجاوز نظام Anti-Cheat": "Anti-Cheat bypass",
    "حماية Anti-Ban": "Anti-Ban protection",
    "Anti-Ban": "Anti-Ban",
    "ESP": "ESP",
    "Aimbot": "Aimbot",
    "iGameGod": "iGameGod",
    "iGMM": "iGMM",
    "وضع الشبح": "Ghost Mode",
    "Ghost Mode": "Ghost Mode",
    "مشاهدة القصص بدون تسجيل المشاهدة": "View stories anonymously",
    "مشاهدة القصص بشكل مخفي": "View stories anonymously",
    "إخفاء قراءة الرسائل": "Hide read receipts",
    "إخفاء حالة قراءة الرسائل": "Hide read receipts",
    "إخفاء مؤشر الكتابة": "Hide typing indicator",
    "الاحتفاظ بالرسائل المحذوفة": "Keep deleted messages",
    "الرسائل المحذوفة": "deleted messages",
    "الوسائط المعروضة لمرة واحدة": "view-once media",
    "وسائط العرض لمرة واحدة": "view-once media",
    "تغيير الموقع الجغرافي": "location spoofing",
    "موقع وهمي": "spoofed location",
    "تغيير الجهاز": "device spoofing",
    "تجاوز قيود الحفظ": "bypass saving restrictions",
    "تجاوز قيود إعادة التوجيه": "bypass forwarding restrictions",
    "تشغيل الصوت في الخلفية": "background audio playback",
    "التنزيل في الخلفية": "background downloads",
    "تنزيل في الخلفية": "background downloads",
    "Picture in Picture": "Picture in Picture",
    "PiP": "PiP",
    "SponsorBlock": "SponsorBlock",
    "Return YouTube Dislike": "Return YouTube Dislike",
    "تخطي المقاطع الدعائية": "skip sponsored segments",
    "تخطي كشف الجلبريك": "jailbreak detection bypass",
    "تجاوز كشف الجلبريك": "jailbreak detection bypass",
    "كشف الجلبريك": "jailbreak detection",
    "بدون جلبريك": "no jailbreak required",
    "ذهب غير محدود": "Unlimited gold",
    "جواهر غير محدودة": "Unlimited gems",
    "عملات غير محدودة": "Unlimited coins",
    "أموال غير محدودة": "Unlimited money",
    "نقود غير محدودة": "Unlimited money",
    "مفاتيح غير محدودة": "Unlimited keys",
    "ذخيرة غير محدودة": "Unlimited ammo",
    "طاقة غير محدودة": "Unlimited energy",
    "حياة غير محدودة": "Unlimited lives",
    "نقاط حياة غير محدودة": "Unlimited HP",
    "نقاط خبرة غير محدودة": "Unlimited XP",
    "معزّزات غير محدودة": "Unlimited boosters",
    "معززات غير محدودة": "Unlimited boosters",
    "نجوم غير محدودة": "Unlimited stars",
    "نيترو غير محدود": "Unlimited nitro",
    "قفزات غير محدودة": "Unlimited jumps",
    "قفزة عالية": "High jump",
    "فتح جميع الأسلحة": "All weapons unlocked",
    "فتح جميع المستويات": "All levels unlocked",
    "فتح جميع المحتويات المميزة": "All premium content unlocked",
    "الوصول إلى أعلى مستوى": "Max level",
    "المستوى الأقصى": "Max level",
    "تسريع اللعبة": "Game speed",
    "موارد مجانية": "Free resources",
    "تجميد العملات": "Freeze coins",
    "تجميد الجواهر": "Freeze gems",
    "العملات والجواهر لا تنقص عند الاستخدام": "Coins and gems do not decrease when used",

    "شهادة مدفوعة": "paid certificate",
    "شهاده مدفوعه": "paid certificate",
    "شهادات مدفوعة": "paid certificates",
    "شهادات مدفوعه": "paid certificates",
    "كيرا بلس": "iKiraPlus",
    "كسر الحماية": "jailbreak",
    "بدون جلبريك": "no jailbreak needed",
    "شهادة مطور": "developer certificate",
    "شهاده مطور": "developer certificate",
    "شهادة مجانية": "free certificate",
    "شهاده مجانيه": "free certificate",
    "شهادة": "certificate",
    "شهاده": "certificate",
    "اعادة توقيع": "re-signing",
    "إعادة توقيع": "re-signing",
    "توقيع التطبيق": "app signing",
    "توقيع": "signing",
    "تفعيل": "activation",
    "تحديث تلقائي": "auto-update",
    "تحديث": "update",
    "نسخة معدلة": "modded version",
    "نسخه معدله": "modded version",
    "نسخة مهكرة": "hacked version",
    "نسخه مهكره": "hacked version",
    "نسخة": "version",
    "نسخه": "version",
    "مهكرة": "hacked",
    "مهكره": "hacked",
    "معدل": "modded",
    "مصدر خارجي": "third-party source",
    "متجر تطبيقات": "app store",
    "متجر": "store",
    "شراء داخل التطبيق": "in-app purchases",
    "مشتريات داخلية": "in-app purchases",
    "بدون اعلانات": "ad-free",
    "بدون إعلانات": "ad-free",
    "اعلانات": "ads",
    "إعلانات": "ads",
    "قناة تليجرام": "Telegram channel",
    "قناة": "channel",
    "جهاز": "device",
    "اصدار": "version",
    "إصدار": "version",
    "مجاني": "free",
    "مجانا": "for free",
    "مدفوع": "paid",
    "متوافق مع": "compatible with",
    "لا يعمل": "not working",
    "يعمل": "working",
    "دعم فني": "support",
    "اشتراك": "subscription",
    "رابط التحميل": "download link",
    "رابط": "link",
    "تحميل": "download",
    "تثبيت": "installation",
    "تحويل لغة": "change the language",
    "كود الدخول": "Access code:",
    "رمز الدخول": "Access code:",
}

_DOMAIN_TERMINOLOGY = domain.compile_terminology(GLOSSARY)
_GLOSSARY_SORTED = sorted({**GLOSSARY, **domain.PHRASES}.items(), key=lambda kv: len(kv[0]), reverse=True)

# Enforce genuinely English descriptions. Translators sometimes preserve a
# short Arabic phrase embedded in an otherwise English sentence.
ARABIC_SCRIPT_PATTERN = re.compile(
    r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]"
)
_ARABIC_TO_LATIN_DIGITS = str.maketrans(
    "٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789"
)


def contains_arabic_script(value):
    return bool(ARABIC_SCRIPT_PATTERN.search(str(value or "")))


def normalize_english_description(value):
    """Repair known mixed-language snippets, but never silently delete Arabic."""
    text = clean_text_keep_lines(value).translate(_ARABIC_TO_LATIN_DIGITS)
    if not contains_arabic_script(text):
        return text

    for arabic_phrase, english_phrase in _GLOSSARY_SORTED:
        if not contains_arabic_script(arabic_phrase):
            continue
        # Only whole Arabic terms: avoid mangling words containing short keys.
        expression = (
            r"(?<![\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF])"
            + re.escape(arabic_phrase)
            + r"(?![\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF])"
        )
        text = re.sub(expression, lambda match: english_phrase, text)

    return clean_text_keep_lines(text)


def _protect_glossary_terms(text):
    return domain.protect(text, _DOMAIN_TERMINOLOGY)


def _restore_glossary_terms(text, tokens):
    for placeholder, english_term in tokens.items():
        loose_pattern = r"\s*".join(re.escape(ch) for ch in placeholder)
        text, count = re.subn(loose_pattern, lambda _: english_term, text, flags=re.IGNORECASE)
        if count != 1:
            raise ValueError(f"Translator lost or duplicated terminology token {placeholder}")
    if re.search(r"QQKIRATERM[0-9]+QQ", text, re.IGNORECASE):
        raise ValueError("Unresolved terminology token")
    return re.sub(r" {2,}", " ", text).strip()


_NEWLINE_TOKEN = "QQNLZXQQ"


def _protect_line_breaks(text):
    """Protect Arabic description line breaks so translation providers cannot flatten them."""
    text = clean_text_keep_lines(text)
    return text.replace("\n", f" {_NEWLINE_TOKEN} ")


def _restore_line_breaks(text):
    """Restore protected line breaks as real newlines; json.dump will serialize them as \n."""
    text = str(text or "")
    loose_pattern = r"\s*".join(re.escape(ch) for ch in _NEWLINE_TOKEN)
    text = re.sub(loose_pattern, "\n", text, flags=re.IGNORECASE)
    return clean_text_keep_lines(text)


def _parse_google_translate_response(raw_body):

    data = json.loads(raw_body)
    segments = data[0] if data else None
    if not segments:
        return ""
    pieces = [seg[0] for seg in segments if seg and seg[0]]
    return "".join(pieces)


def _translate_via_mymemory(protected_text):
    params = {
        "q": protected_text,
        "langpair": "ar|en",
    }
    if MYMEMORY_EMAIL:
        params["de"] = MYMEMORY_EMAIL

    request = urllib.request.Request(
        f"{MYMEMORY_TRANSLATE_URL}?{urllib.parse.urlencode(params)}",
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
            ),
        },
        method="GET",
    )

    last_error = None
    max_attempts = 3
    for attempt in range(1, max_attempts + 1):
        _translate_rate_limiter.acquire()
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                raw_body = response.read().decode("utf-8")
            payload = json.loads(raw_body)
            if payload.get("responseStatus") not in (200, "200"):
                raise RuntimeError(f"MyMemory responseStatus {payload.get('responseStatus')}: {payload.get('responseDetails')}")
            result = clean_text(payload.get("responseData", {}).get("translatedText"))
            if not result or "MYMEMORY WARNING" in result.upper():
                raise RuntimeError("MyMemory returned an empty or invalid translation")
            return result
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, json.JSONDecodeError, RuntimeError) as exc:
            last_error = RuntimeError(f"MyMemory request failed: {exc}")
            if attempt < max_attempts:
                time.sleep(attempt * 2)

    raise last_error or RuntimeError("MyMemory failed")


# A single HTTP 429 should pause Google requests for all translation workers.
# Repeated retries against a throttled endpoint caused the EN sync to fail.
_google_cooldown_until = 0.0
_google_cooldown_lock = threading.Lock()


def _translate_via_google(protected_text):
    global _google_cooldown_until
    with _google_cooldown_lock:
        if time.monotonic() < _google_cooldown_until:
            raise RuntimeError("Google Translate is rate-limited; trying MyMemory")
    params = urllib.parse.urlencode(
        {
            "client": "gtx",
            "sl": "ar",
            "tl": "en",
            "dt": "t",
            "q": protected_text,
        }
    )
    request = urllib.request.Request(
        f"{GOOGLE_TRANSLATE_URL}?{params}",
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
            ),
        },
        method="GET",
    )

    last_error = None
    max_attempts = 4
    for attempt in range(1, max_attempts + 1):
        _translate_rate_limiter.acquire()
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                raw_body = response.read().decode("utf-8")
            result = clean_text(_parse_google_translate_response(raw_body))
            if not result:
                raise RuntimeError("Google Translate returned an empty translation")
            return result
        except urllib.error.HTTPError as exc:
            last_error = RuntimeError(f"Google Translate HTTP {exc.code}")
            if exc.code in {429, 403}:
                with _google_cooldown_lock:
                    _google_cooldown_until = max(_google_cooldown_until, time.monotonic() + 180)
                print("⏳ Google Translate throttled; using MyMemory during a 3-minute cooldown", flush=True)
                raise last_error
            if exc.code not in {408, 500, 502, 503, 504}:
                raise last_error
        except (urllib.error.URLError, TimeoutError, IndexError, json.JSONDecodeError) as exc:
            last_error = RuntimeError(f"Google Translate request failed: {exc}")

        if attempt < max_attempts:
            time.sleep(attempt * 2)

    raise last_error or RuntimeError("Google Translate failed")


def _translate_with_provider(text, provider):
    protected_text, glossary_tokens = _protect_glossary_terms(_protect_line_breaks(text))
    raw_translation = provider(protected_text)
    expected_breaks = text.count("\n")
    result = _restore_line_breaks(_restore_glossary_terms(raw_translation, glossary_tokens))
    result = normalize_english_description(result)
    if not result or contains_arabic_script(result):
        raise ValueError("translation still contains Arabic characters or is empty")
    if result.count("\n") != expected_breaks:
        raise ValueError("translator changed the source line structure")
    return result


def _translate_mymemory_safe(text):
    """Only the fallback needs the small request budget; preserve word boundaries."""
    protected, _ = _protect_glossary_terms(_protect_line_breaks(text))
    if len(protected.encode("utf-8")) <= 450:
        return _translate_with_provider(text, _translate_via_mymemory)

    midpoint = len(text) // 2
    cuts = list(re.finditer(r"\s+", text))
    if not cuts:
        raise ValueError("MyMemory request too large and has no safe split point")
    cut = min(cuts, key=lambda m: abs(m.start() - midpoint))
    left, right = text[:cut.start()].strip(), text[cut.end():].strip()
    if not left or not right:
        raise ValueError("MyMemory request could not be safely split")
    separator = "\n" * cut.group().count("\n") or " "
    return _translate_mymemory_safe(left) + separator + _translate_mymemory_safe(right)


def _translate_line_to_english(text):
    text = clean_text_keep_lines(text)
    if not text:
        return ""
    if not contains_arabic_script(text):
        return text
    try:
        return _translate_with_provider(text, _translate_via_google)
    except Exception as google_error:
        try:
            return _translate_mymemory_safe(text)
        except Exception as fallback_error:
            raise RuntimeError(
                f"All translation providers failed — Google: {google_error} | MyMemory: {fallback_error}"
            ) from fallback_error


# Google can retain substantially more context than the old 260-character
# chunks. MyMemory is split to its own byte limit only if Google fails.
TRANSLATION_CHUNK_CHARS = max(260, min(1800, int(os.getenv("DOMAIN_TRANSLATION_CHUNK_CHARS", "1000"))))


def _split_translation_chunks(text, limit=None):
    """Pack full adjacent lines; never slice a sentence in the middle of a word."""
    text = clean_text_keep_lines(text)
    if not text:
        return []
    limit = max(100, int(limit or TRANSLATION_CHUNK_CHARS))
    chunks, current = [], []
    for line in text.split("\n"):
        if current and len("\n".join(current + [line])) > limit:
            chunks.append("\n".join(current))
            current = []
        current.append(line)
    if current:
        chunks.append("\n".join(current))
    return [chunk for chunk in chunks if chunk.strip()]


def _translate_unknown_lines(text):
    # A long single line is kept intact for Google; the fallback splits on
    # whitespace only when necessary. Preserve paragraph breaks between blocks.
    chunks = _split_translation_chunks(text)
    return "\n".join(_translate_line_to_english(chunk) for chunk in chunks)


def translate_to_english(text):
    text = clean_text_keep_lines(text)
    if not text:
        return ""
    return domain.memory_translate(text, _translate_unknown_lines)


def app_identity_for_translation(app):
    keys = strong_identity_keys(app, include_url=True)
    for prefix in ("id:", "bundle:", "url:"):
        for key in keys:
            if key.startswith(prefix):
                return key
    return name_identity_key(app)


# Limit in-flight requests to prevent Google/MyMemory burst throttling.
TRANSLATE_WORKERS = max(1, min(2, int(os.getenv("TRANSLATE_WORKERS", "2"))))

EN_SOURCE_URL = "https://ikiraplus.pages.dev/IPA-EN.json"


TRANSLATION_FORMAT_VERSION = 5
DOMAIN_TRANSLATION_VERSION = 1


def build_english_source(ar_source, old_ar_source=None, old_en_source=None):
    # Exact-match, human-reviewed translations for descriptions that exceeded
    # public API limits. Never use an override if the Arabic source changed.
    curated_descriptions = {}
    if os.path.isfile("translation-overrides.json"):
        with open("translation-overrides.json", "r", encoding="utf-8") as handle:
            override_data = json.load(handle)
        curated_descriptions = override_data.get("descriptions", {})
        if not isinstance(curated_descriptions, dict):
            raise ValueError("translation-overrides.json: descriptions must be a dictionary")
    curated_count = 0
    upgraded_count = 0

    if not isinstance(old_en_source, dict) or old_en_source.get("translationFormatVersion") != TRANSLATION_FORMAT_VERSION:
        if isinstance(old_en_source, dict) and old_en_source.get("apps"):
            print("♻️ Translation logic changed since the last run — retranslating everything once.")
        old_en_source = None

    old_ar_apps = get_apps(old_ar_source)
    old_en_apps = get_apps(old_en_source)

    old_ar_by_key = {}
    old_en_by_key = {}
    for app in old_ar_apps:
        key = app_identity_for_translation(app)
        if key:
            old_ar_by_key[key] = app
    for app in old_en_apps:
        key = app_identity_for_translation(app)
        if key:
            old_en_by_key[key] = app

    output = copy.deepcopy(ar_source)
    output["sourceURL"] = EN_SOURCE_URL
    translated = 0
    reused = 0
    empty = 0
    pending = []
    credited_apps = []

    for app in output.get("apps", []):
        if not isinstance(app, dict):
            continue

        key = app_identity_for_translation(app)
        old_ar = old_ar_by_key.get(key) if key else None
        old_en = old_en_by_key.get(key) if key else None

        # Translate and compare only the description body. The explicit credit
        # is copied verbatim afterwards, so adding it never triggers retranslation.
        arabic_body, has_credit = split_emulator_credit(app.get("localizedDescription"))
        old_ar_body, _ = split_emulator_credit(old_ar.get("localizedDescription") if old_ar else None)
        old_en_body, _ = split_emulator_credit(old_en.get("localizedDescription") if old_en else None)
        arabic_description = clean_text_keep_lines(arabic_body)
        old_ar_description = clean_text_keep_lines(old_ar_body)
        existing_english = normalize_english_description(old_en_body)
        if has_credit:
            credited_apps.append(app)

        if not arabic_description:
            app["localizedDescription"] = ""
            empty += 1
            continue

        # Explicit human-reviewed overrides must win over cached MT.
        override = curated_descriptions.get(str(app.get("id") or ""))
        if isinstance(override, dict) and (
            clean_text_keep_lines(override.get("arabic")) == arabic_description
        ):
            reviewed_english = normalize_english_description(override.get("english"))
            if reviewed_english and not contains_arabic_script(reviewed_english):
                app["localizedDescription"] = reviewed_english
                curated_count += 1
                continue

        if (existing_english and not contains_arabic_script(existing_english)
                and old_ar_description == arabic_description):
            upgraded = domain.upgrade_cached(arabic_description, existing_english)
            app["localizedDescription"] = upgraded
            if upgraded != existing_english:
                upgraded_count += 1
            else:
                reused += 1
            continue

        pending.append((app, arabic_description, existing_english))

    failed = 0
    if pending:
        print(f"🌐 Translating {len(pending)} app(s) using up to {TRANSLATE_WORKERS} workers", flush=True)
        with ThreadPoolExecutor(max_workers=min(TRANSLATE_WORKERS, len(pending))) as executor:
            future_to_item = {
                executor.submit(translate_to_english, arabic_description): (app, arabic_description, fallback_english)
                for app, arabic_description, fallback_english in pending
            }
            for future in as_completed(future_to_item):
                app, arabic_description, fallback_english = future_to_item[future]
                app_label = clean_text(app.get("name") or app.get("id"))
                try:
                    app["localizedDescription"] = future.result()
                    translated += 1
                    print(f"🌐 Translated ({translated}/{len(pending)}): {app_label}", flush=True)
                except Exception as exc:
                    failed += 1
                    if fallback_english and not contains_arabic_script(fallback_english):
                        app["localizedDescription"] = fallback_english
                        print(f"⚠️ Translation failed for {app_label} ({exc}); kept previous English text")
                    else:
                        app["localizedDescription"] = ""
                        print(f"⚠️ Translation failed for {app_label} ({exc}); no previous English text available, left empty")

    print(f"🌐 English descriptions translated: {translated}")
    print(f"♻️ English descriptions reused: {reused}")
    print(f"🧠 Cached descriptions upgraded with reviewed terminology: {upgraded_count}")
    print(f"✅ Exact-match reviewed English descriptions: {curated_count}")
    if failed:
        print(f"⚠️ English descriptions that failed to translate this run: {failed}")
    print(f"ℹ️ Apps without Arabic descriptions: {empty}")

    # Do not publish an English source if any nonempty Arabic note was left
    # untranslated, including a previously cached partial translation.
    invalid_descriptions = []
    for app in output.get("apps", []):
        if not isinstance(app, dict):
            continue
        description = clean_text_keep_lines(app.get("localizedDescription"))
        if contains_arabic_script(description):
            invalid_descriptions.append(f"{app.get('id')}: Arabic characters remain")
        elif not description:
            source_app = next(
                (item for item in get_apps(ar_source)
                 if item.get("id") == app.get("id")), None
            )
            if source_app and clean_text_keep_lines(split_emulator_credit(source_app.get("localizedDescription"))[0]):
                invalid_descriptions.append(f"{app.get('id')}: English translation is missing")
    if invalid_descriptions:
        raise ValueError(
            "IPA-EN validation failed: " + "; ".join(invalid_descriptions[:15])
        )

    # Only the exact branded footer is exempt from the English-language check.
    for app in credited_apps:
        app["localizedDescription"] = append_emulator_credit(app.get("localizedDescription"))

    translate_categories(output, old_ar_source=old_ar_source, old_en_source=old_en_source)
    translate_news_captions(output, old_ar_source=old_ar_source, old_en_source=old_en_source)

    output["translationFormatVersion"] = TRANSLATION_FORMAT_VERSION
    output["domainTranslationVersion"] = DOMAIN_TRANSLATION_VERSION

    return output


def translate_categories(output, old_ar_source=None, old_en_source=None):

    old_ar_apps = get_apps(old_ar_source)
    old_en_apps = get_apps(old_en_source)
    old_ar_by_key = {}
    old_en_by_key = {}
    for app in old_ar_apps:
        key = app_identity_for_translation(app)
        if key:
            old_ar_by_key[key] = app
    for app in old_en_apps:
        key = app_identity_for_translation(app)
        if key:
            old_en_by_key[key] = app

    # These both belong to the existing Games section, not new translated groups.
    # Also covers a translate-only run against an older Arabic catalog.
    category_map = {"ألعاب": "Games", "ألعاب محاكيات": "Games", "العاب محاكيات": "Games"}
    pending_categories = set()

    for app in output.get("apps", []):
        if not isinstance(app, dict):
            continue
        category = clean_text(app.get("category"))
        if not category:
            continue

        key = app_identity_for_translation(app)
        old_ar = old_ar_by_key.get(key) if key else None
        old_en = old_en_by_key.get(key) if key else None
        old_ar_category = clean_text(old_ar.get("category")) if old_ar else ""
        existing_english_category = clean_text(old_en.get("category")) if old_en else ""

        if existing_english_category and old_ar_category == category:
            category_map.setdefault(category, existing_english_category)
        else:
            pending_categories.add(category)

    pending_categories -= set(category_map.keys())

    if pending_categories:
        with ThreadPoolExecutor(max_workers=min(TRANSLATE_WORKERS, len(pending_categories))) as executor:
            future_to_category = {
                executor.submit(translate_to_english, category): category
                for category in pending_categories
            }
            failed_categories = 0
            for future in as_completed(future_to_category):
                category = future_to_category[future]
                try:
                    category_map[category] = future.result()
                except Exception as exc:
                    failed_categories += 1
                    category_map[category] = ""
                    print(f"⚠️ Category translation failed for '{category}' ({exc}); left empty (no previous English text)")
        print(f"🌐 Categories translated: {len(pending_categories) - failed_categories}")

    for app in output.get("apps", []):
        if not isinstance(app, dict):
            continue
        category = clean_text(app.get("category"))
        if category and category in category_map:
            app["category"] = category_map[category]
        if app.get("_kiraSecondaryCategory") == "ألعاب محاكيات":
            app["_kiraSecondaryCategory"] = "Emulator Games"


EN_NEWS_IMAGE_OVERRIDES = {
    "com.ikiraplus.certpaid": "https://ikiraplus-assets.pages.dev/images/cert-en.png",
}


def translate_news_captions(output, old_ar_source=None, old_en_source=None):

    news_list = output.get("news")
    if not isinstance(news_list, list):
        return

    old_ar_news = old_ar_source.get("news") if isinstance(old_ar_source, dict) else None
    old_en_news = old_en_source.get("news") if isinstance(old_en_source, dict) else None

    def by_identifier(items):
        result = {}
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict) and not is_empty(item.get("identifier")):
                    result[clean_text(item.get("identifier"))] = item
        return result

    old_ar_by_id = by_identifier(old_ar_news)
    old_en_by_id = by_identifier(old_en_news)

    for item in news_list:
        if not isinstance(item, dict):
            continue

        identifier = clean_text(item.get("identifier"))

        if identifier in EN_NEWS_IMAGE_OVERRIDES:
            item["imageURL"] = EN_NEWS_IMAGE_OVERRIDES[identifier]

        old_ar_item = old_ar_by_id.get(identifier)
        old_en_item = old_en_by_id.get(identifier)

        for field in ("title", "caption"):
            text = clean_text_keep_lines(item.get(field))
            if not text:
                continue

            old_ar_text = clean_text_keep_lines(old_ar_item.get(field)) if old_ar_item else ""
            existing_english = clean_text_keep_lines(old_en_item.get(field)) if old_en_item else ""

            if existing_english and old_ar_text == text:
                item[field] = existing_english
            else:
                try:
                    item[field] = translate_to_english(text)
                except Exception as exc:
                    if existing_english:
                        item[field] = existing_english
                        print(f"⚠️ News '{field}' translation failed for {identifier} ({exc}); kept previous English text")
                    else:
                        item[field] = ""
                        print(f"⚠️ News '{field}' translation failed for {identifier} ({exc}); no previous English text available, left empty")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", default="jom.json", help="Path to jom.json")
    parser.add_argument("--target", default="target_repo/IPA-AR.json", help="Path to target IPA-AR.json source file")
    parser.add_argument("--target-en", default=None, help="Optional path to IPA-EN.json; generated from the Arabic output")
    parser.add_argument("--today", default=None, help="Override today's date as YYYY-MM-DD, useful for tests")
    parser.add_argument(
        "--translate-only",
        action="store_true",
        help=(
            "Skip the source sync entirely and only (re)generate IPA-EN.json from an "
            "already-existing IPA-AR.json (given via --target). Used to run AR->EN "
            "translation as its own independent job, decoupled from the AR sync."
        ),
    )
    parser.add_argument(
        "--old-target",
        default=None,
        help=(
            "Translate-only mode: path to the previous version of IPA-AR.json (e.g. from "
            "git history), used to detect which descriptions actually changed so unchanged "
            "ones can reuse their existing English translation instead of re-translating."
        ),
    )
    args = parser.parse_args()

    if args.translate_only:
        if not args.target_en:
            raise SystemExit("--translate-only requires --target-en")

        ar_source = load_json_file(args.target)
        old_ar_source = load_json_file(args.old_target, required=False) if args.old_target else None
        old_en_source = load_json_file(args.target_en, required=False)

        english_source = build_english_source(
            ar_source,
            old_ar_source=old_ar_source,
            old_en_source=old_en_source,
        )
        hard_write_json(args.target_en, english_source)

        english_written = load_json_file(args.target_en)
        if len(get_apps(english_written)) != len(get_apps(ar_source)):
            raise ValueError("IPA-EN.json app count does not match IPA-AR.json")
        print(f"✅ target synced: {args.target_en}")
        print(f"✅ apps written: {len(get_apps(english_written))}")
        return

    jom_source = load_json_file(args.source)
    target_source = load_json_file(args.target, required=False)
    old_en_source = load_json_file(args.target_en, required=False) if args.target_en else None

    output_source, report = build_source_from_regram(jom_source, target_source, today=args.today)
    validate_output(output_source, report["source_records"], report["ignored_before_start"])
    hard_write_json(args.target, output_source)

    written = load_json_file(args.target)
    validate_output(written, report["source_records"], report["ignored_before_start"])

    if args.target_en:
        english_source = build_english_source(
            written,
            old_ar_source=target_source,
            old_en_source=old_en_source,
        )
        hard_write_json(args.target_en, english_source)
        english_written = load_json_file(args.target_en)
        if len(get_apps(english_written)) != len(get_apps(written)):
            raise ValueError("IPA-EN.json app count does not match IPA-AR.json")
        print(f"✅ target synced: {args.target_en}")

    apps = written["apps"]
    print_report(args.target, report, len(apps))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"❌ sync failed: {exc}", file=sys.stderr)
        sys.exit(1)
