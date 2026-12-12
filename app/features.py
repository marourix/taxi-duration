"""Recette identique à build_features dans le notebook (version v1)."""

import pandas as pd

FEATURE_COLUMNS = [
    "pickup_zone", "dropoff_zone", "route", "hour", "day_of_week", "weekday_hour"
]


def build_features(data: pd.DataFrame) -> pd.DataFrame:
    # L'index conserve la correspondance entre les colonnes d'une même course.
    features = pd.DataFrame(index=data.index)
    features["pickup_zone"] = data["PULocationID"].astype(str)
    features["dropoff_zone"] = data["DOLocationID"].astype(str)
    # Couple de zones, pas itinéraire GPS.
    features["route"] = features["pickup_zone"] + "_" + features["dropoff_zone"]
    departure = pd.to_datetime(data["tpep_pickup_datetime"])
    features["hour"] = departure.dt.hour.astype(str)
    features["day_of_week"] = departure.dt.dayofweek.astype(str)
    features["weekday_hour"] = features["day_of_week"] + "_" + features["hour"]
    return features
