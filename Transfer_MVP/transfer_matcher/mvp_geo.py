"""Offline ZIP points from the Census Gazetteer and verified institutional sources."""
import csv
from hashlib import sha256
import io
import json
import math
from pathlib import Path
import re

from .config import ROOT

SOURCE = "US Census 2020 ZCTA Gazetteer"
CENSUS_URL = "https://www.census.gov/geographies/reference-files/time-series/geo/gazetteer-files.2020.html"
DEFAULT_PATH = ROOT / "data" / "zcta_2020.csv"
METHOD = "zip_representative_point_haversine"
EARTH_MILES = 3958.76


def is_zip(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9]{5}", value) is not None


def haversine_miles(origin, destination):
    lat1, lon1 = map(math.radians, origin)
    lat2, lon2 = map(math.radians, destination)
    a = math.sin((lat2 - lat1) / 2) ** 2
    a += math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_MILES * math.asin(math.sqrt(min(1, max(0, a))))


def _load_institutional_points(path):
    content = path.read_bytes()
    records = json.loads(content)
    if not isinstance(records, list):
        raise ValueError("Expected a list of institutional ZIP points")
    points = {}
    for record in records:
        zipcode = record["zip_code"]
        lat, lon = record["latitude"], record["longitude"]
        label, url = record["label"], record["source_url"]
        postal_url = record["postal_reference_url"]
        if (not is_zip(zipcode) or zipcode in points
                or type(lat) not in (int, float) or type(lon) not in (int, float)
                or not (-90 <= lat <= 90 and -180 <= lon <= 180)
                or not isinstance(label, str) or not label.strip()
                or not all(isinstance(link, str) and link.startswith("https://") for link in (url, postal_url))):
            raise ValueError("Invalid institutional ZIP point")
        points[zipcode] = ((lat, lon), {"kind": "institutional", "label": label, "url": url,
                                       "postal_reference_url": postal_url})
    return points, sha256(content).hexdigest()


class ZipResolver:
    def __init__(self, points=None, version=None, institutional=None):
        self.points = points
        self.version = version
        self.institutional = {} if institutional is None else institutional

    @classmethod
    def load(cls, path=DEFAULT_PATH):
        path = Path(path)
        try:
            content = path.read_bytes()
            digest = sha256(content).hexdigest()
            metadata = json.loads(path.with_suffix(".source.json").read_text(encoding="utf-8"))
            if metadata["source_version"] != SOURCE or metadata["csv_sha256"] != digest:
                raise ValueError("Coordinate file does not match source metadata")
            reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig")), strict=True)
            if reader.fieldnames != ["zip_code", "latitude", "longitude"]:
                raise ValueError("Invalid coordinate columns")
            points = {}
            for row in reader:
                zipcode = row["zip_code"]
                lat, lon = float(row["latitude"]), float(row["longitude"])
                if not is_zip(zipcode) or zipcode in points or not (-90 <= lat <= 90 and -180 <= lon <= 180):
                    raise ValueError("Invalid coordinate row")
                points[zipcode] = (lat, lon)
            if not points or len(points) != metadata["records"]:
                raise ValueError("Coordinate row count does not match source metadata")
        except (OSError, ValueError, TypeError, KeyError, csv.Error):
            return cls()
        version = SOURCE + " / sha256:" + digest
        try:
            institutional, supplemental_digest = _load_institutional_points(
                path.with_name("institutional_zip_points.json"))
        except (OSError, ValueError, TypeError, KeyError):
            return cls(points, version)
        return cls(points, version + " / institutional sha256:" + supplemental_digest, institutional)

    def lookup(self, zipcode):
        if self.points is None or not is_zip(zipcode):
            return None
        if zipcode in self.points:
            return self.points[zipcode]
        extra = self.institutional.get(zipcode)
        return extra[0] if extra else None

    def point_source(self, zipcode):
        if self.points is None or not is_zip(zipcode):
            return None
        if zipcode in self.points:
            return {"kind": "census_zcta", "label": SOURCE, "url": CENSUS_URL}
        extra = self.institutional.get(zipcode)
        return dict(extra[1]) if extra else None

    def distance(self, origin_zip, school_zip):
        origin = self.lookup(origin_zip)
        destination = self.lookup(school_zip)
        distance = None
        if self.points is None:
            reason = "geo_data_unavailable"
        elif origin_zip is None:
            reason = "origin_zip_missing"
        elif origin is None:
            reason = "origin_zip_unmapped"
        elif school_zip is None:
            reason = "school_zip_missing"
        elif destination is None:
            reason = "school_zip_unmapped"
        else:
            distance = haversine_miles(origin, destination)
            reason = "distance_calculated"
        return {"status": "known" if distance is not None else "unknown",
                "miles": distance, "method": METHOD, "source_version": self.version,
                "school_zip": school_zip, "school_point_source": self.point_source(school_zip),
                "reason_code": reason}
