"""Tableau de bord métier Streamlit — Real-Time Urban Mobility Intelligence.

Toutes les données proviennent de l'API FastAPI (variable API_URL).
Lancement local : ``streamlit run frontend/app.py``
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import pandas as pd
import plotly.express as px
import pydeck as pdk
import streamlit as st

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core import rules  # noqa: E402
from frontend import view_helpers as vh  # noqa: E402
from frontend.api_client import ApiClient, ApiError  # noqa: E402

API_URL = os.getenv("API_URL", "http://localhost:8000")
PARIS_VIEW = pdk.ViewState(latitude=48.8566, longitude=2.3522, zoom=11.2, pitch=0)
HISTORY_CHOICES = {"6 heures": 6, "24 heures": 24, "48 heures": 48, "7 jours": 168}

st.set_page_config(page_title="Urban Mobility Intelligence", page_icon="🚲", layout="wide")
client = ApiClient(API_URL)


@st.cache_data(ttl=30, show_spinner=False)
def cached(method: str, *args: Any) -> Any:
    return getattr(client, method)(*args)


def frozen(filters: dict[str, Any]) -> tuple[tuple[str, Any], ...]:
    return tuple(sorted(filters.items()))


def load(method: str, *args: Any) -> Any:
    args = tuple(dict(arg) if isinstance(arg, tuple) else arg for arg in args)
    return cached(method, *args)


# ---------------------------------------------------------------- barre latérale
st.sidebar.title("🎛️ Filtres")
try:
    types = ["Tous", *load("vehicle_types")]
except ApiError as exc:
    st.error(f"API indisponible : {exc}")
    st.stop()

critical_only = st.sidebar.toggle("⚠️ Uniquement batterie < 20 %", value=False)
battery_range = st.sidebar.slider("Batterie (%)", 0, 100, (0, 100), step=5)
range_km = st.sidebar.slider("Autonomie (km)", 0, 100, (0, 100), step=5)
availability = st.sidebar.radio("Disponibilité", list(vh.AVAILABILITY_CHOICES), horizontal=True)
vehicle_type = st.sidebar.selectbox("Type de véhicule", types)
history_label = st.sidebar.selectbox("Période de l'historique", list(HISTORY_CHOICES), index=1)

st.sidebar.divider()
auto_refresh = st.sidebar.toggle("Actualisation automatique (60 s)", value=True)
if st.sidebar.button("🔄 Actualiser maintenant", use_container_width=True):
    cached.clear()

filters = vh.build_filters(
    (float(battery_range[0]), float(battery_range[1])),
    (float(range_km[0]), float(range_km[1])),
    availability,
    vehicle_type,
    critical_only,
)
st.sidebar.caption(f"API : `{API_URL}`")


def render_dashboard() -> None:
    key = frozen(filters)
    try:
        kpis = load("kpis", key)
        vehicles = load("vehicles", key)
        battery = load("stats", "battery", key)
        ranges = load("stats", "range", key)
        statuses = load("stats", "status", key)
        levels = load("stats", "battery-levels", key)
        weather = load("weather")
    except ApiError as exc:
        st.error(str(exc))
        return
    try:
        history = load("history", HISTORY_CHOICES[history_label])["items"]
        history_error = None
    except ApiError as exc:
        history, history_error = [], str(exc)

    # ------------------------------------------------------------ en-tête
    st.title("🚲 Real-Time Urban Mobility Intelligence — Dott Paris")
    ingestion = kpis.get("last_ingestion") or {}
    info = f"**Dernière ingestion :** {vh.format_datetime(ingestion.get('started_at'))}"
    if weather:
        info += (
            f" · **Météo :** {vh.format_number(weather.get('temperature_c'), ' °C')}, "
            f"humidité {vh.format_number(weather.get('humidity_pct'), ' %', 0)}, "
            f"pluie {vh.format_number(weather.get('precipitation_mm'), ' mm')}, "
            f"vent {vh.format_number(weather.get('wind_speed_kmh'), ' km/h')}"
        )
    st.markdown(info)
    st.caption(
        "Disponible = ni désactivé ni réservé (règle simplifiée, pas une garantie de "
        "disponibilité commerciale)."
    )

    # ------------------------------------------------------------ KPI
    row1 = st.columns(4)
    row1[0].metric("Véhicules", kpis["total_vehicles"])
    row1[1].metric("Disponibles", kpis["available_vehicles"])
    row1[2].metric("Batterie moyenne", vh.format_number(kpis["avg_battery_pct"], " %"))
    row1[3].metric("Critiques (< 20 %)", kpis["critical_vehicles"])
    row2 = st.columns(4)
    row2[0].metric("Désactivés", kpis["disabled_vehicles"])
    row2[1].metric("Réservés", kpis["reserved_vehicles"])
    row2[2].metric("Autonomie moyenne", vh.format_number(kpis["avg_range_km"], " km"))
    row2[3].metric("Batterie faible (20-40 %)", kpis["low_battery_vehicles"])

    # ------------------------------------------------------------ carte
    st.subheader("🗺️ Carte des véhicules")
    points = vh.map_points(vehicles["items"])
    if points:
        layer = pdk.Layer(
            "ScatterplotLayer",
            id="vehicles",
            data=points,
            get_position="[lon, lat]",
            get_fill_color="color",
            get_radius=25,
            radius_min_pixels=2,
            radius_max_pixels=8,
            pickable=True,
        )
        deck = pdk.Deck(
            layers=[layer],
            initial_view_state=PARIS_VIEW,
            map_style=None,
            tooltip={
                "html": "<b>{vehicle_id}</b><br/>Batterie : {battery_label}<br/>"
                "Autonomie : {range_label}<br/>{status_label}"
            },
        )
        map_col, detail_col = st.columns([3, 1])
        with map_col:
            event = st.pydeck_chart(
                deck, on_select="rerun", selection_mode="single-object", key="vehicle_map"
            )
            st.caption("🔴 critique (< 20 %) · 🟠 faible (20-40 %) · 🟢 correct (≥ 40 %)")
        with detail_col:
            render_vehicle_detail(event)
    else:
        st.info("Aucun véhicule ne correspond aux filtres.")

    # ------------------------------------------------------------ graphiques
    st.subheader("📊 Analyse de la flotte")
    col_a, col_b = st.columns(2)
    battery_df = pd.DataFrame(battery)
    if not battery_df.empty:
        battery_df["niveau"] = battery_df["min"].map(lambda v: vh.LEVEL_LABELS[rules.battery_level(v)])
        col_a.plotly_chart(
            px.bar(
                battery_df,
                x="bucket",
                y="count",
                color="niveau",
                color_discrete_map={vh.LEVEL_LABELS[k]: vh.LEVEL_COLORS[k] for k in vh.LEVEL_LABELS},
                labels={"bucket": "Batterie (%)", "count": "Véhicules"},
                title="Répartition des niveaux de batterie",
            ),
            use_container_width=True,
        )
    range_df = pd.DataFrame(ranges)
    if not range_df.empty:
        col_b.plotly_chart(
            px.bar(
                range_df,
                x="bucket",
                y="count",
                labels={"bucket": "Autonomie (km)", "count": "Véhicules"},
                title="Distribution des autonomies",
            ),
            use_container_width=True,
        )

    col_c, col_d = st.columns(2)
    status_df = pd.DataFrame(vh.status_rows(statuses))
    if not status_df.empty and status_df["véhicules"].sum() > 0:
        col_c.plotly_chart(
            px.pie(status_df, names="statut", values="véhicules", title="Répartition des statuts"),
            use_container_width=True,
        )
    level_df = pd.DataFrame(vh.level_rows(levels))
    if not level_df.empty:
        col_d.plotly_chart(
            px.bar(
                level_df,
                x="niveau",
                y="véhicules",
                color="niveau",
                color_discrete_sequence=list(level_df["couleur"]),
                title="Véhicules par niveau de batterie",
            ),
            use_container_width=True,
        )

    st.subheader(f"📈 Historique ({history_label}, Cassandra)")
    if history_error:
        st.warning(f"Historique indisponible : {history_error}")
    elif not history:
        st.info("Pas encore d'historique : il se construit à chaque exécution de l'ETL.")
    else:
        history_df = pd.DataFrame(history)
        history_df["snapshot_ts"] = pd.to_datetime(history_df["snapshot_ts"], utc=True).dt.tz_convert(
            "Europe/Paris"
        )
        col_e, col_f = st.columns(2)
        col_e.plotly_chart(
            px.line(
                history_df,
                x="snapshot_ts",
                y="avg_battery_pct",
                markers=True,
                labels={"snapshot_ts": "Heure", "avg_battery_pct": "Batterie moyenne (%)"},
                title="Évolution de la batterie moyenne",
            ),
            use_container_width=True,
        )
        col_f.plotly_chart(
            px.line(
                history_df,
                x="snapshot_ts",
                y="critical_vehicles",
                markers=True,
                color_discrete_sequence=[vh.LEVEL_COLORS["critical"]],
                labels={"snapshot_ts": "Heure", "critical_vehicles": "Véhicules critiques"},
                title="Évolution du nombre de véhicules critiques",
            ),
            use_container_width=True,
        )

    # ------------------------------------------------------------ tableau
    st.subheader("📋 Véhicules filtrés")
    table = pd.DataFrame(vehicles["items"])
    if not table.empty:
        table = table.sort_values("battery_pct", na_position="last")
        st.dataframe(
            table[["vehicle_id", "vehicle_type", "battery_pct", "range_km", "is_available",
                   "is_disabled", "is_reserved", "last_reported"]],
            use_container_width=True,
            hide_index=True,
        )
        st.caption(f"{vehicles['total']} véhicule(s) correspondant aux filtres.")


def render_vehicle_detail(event: Any) -> None:
    st.markdown("**Fiche véhicule**")
    selected = (event.selection.get("objects", {}) if event else {}).get("vehicles", [])
    if not selected:
        st.caption("Cliquez sur un point de la carte pour afficher sa fiche.")
        return
    vehicle_id = selected[0].get("vehicle_id")
    try:
        detail = client.vehicle(vehicle_id)
    except ApiError as exc:
        st.error(str(exc))
        return
    if not detail:
        st.warning("Véhicule introuvable dans le dernier snapshot.")
        return
    st.markdown(
        f"- **ID :** `{detail['vehicle_id']}`\n"
        f"- **Type :** {detail['vehicle_type']}\n"
        f"- **Batterie :** {vh.format_number(detail['battery_pct'], ' %')}\n"
        f"- **Autonomie :** {vh.format_number(detail['range_km'], ' km')}\n"
        f"- **Disponible :** {'oui' if detail['is_available'] else 'non'}\n"
        f"- **Désactivé :** {'oui' if detail['is_disabled'] else 'non'}\n"
        f"- **Réservé :** {'oui' if detail['is_reserved'] else 'non'}\n"
        f"- **Position :** {detail['lat']:.5f}, {detail['lon']:.5f}\n"
        f"- **Dernière remontée :** {vh.format_datetime(detail['last_reported'])}"
    )


if auto_refresh:
    st.fragment(run_every="60s")(render_dashboard)()
else:
    render_dashboard()
