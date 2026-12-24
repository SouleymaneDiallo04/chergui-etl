"""Chergui — tableau de bord public. Lit l'entrepôt ; ne calcule rien qui ne soit déjà testé en amont."""

from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

import data

DAYS_FR = ["lun", "mar", "mer", "jeu", "ven", "sam", "dim"]


def risk_map(risk: pd.DataFrame) -> alt.LayerChart:
    """Le Maroc (contour Natural Earth, domaine public) et les villes colorées par le risque."""
    import json
    from pathlib import Path

    geo = json.loads((Path(__file__).parent / "morocco.geojson").read_text(encoding="utf-8"))
    land = alt.Chart(alt.Data(values=geo["features"])).mark_geoshape(fill="#EDE7DF", stroke="#EDE7DF", strokeWidth=0.6)
    pts = alt.Chart(risk).encode(longitude="longitude:Q", latitude="latitude:Q")
    dots = pts.mark_circle(opacity=0.95).encode(
        size=alt.Size("p:Q", scale=alt.Scale(domain=[0, 1], range=[90, 1400]), legend=None),
        color=alt.Color(
            "p:Q",
            title="probabilité",
            scale=alt.Scale(scheme="orangered", domain=[0, 1]),
            legend=alt.Legend(format="%", orient="bottom", title="probabilité de Chergui"),
        ),
        stroke=alt.condition("datum.rule", alt.value("#1F2430"), alt.value("#FFFFFF")),
        strokeWidth=alt.condition("datum.rule", alt.value(2.5), alt.value(1)),
        tooltip=[
            alt.Tooltip("city_name:N", title="ville"),
            alt.Tooltip("p:Q", title="probabilité max", format=".0%"),
            alt.Tooltip("tmax:Q", title="tmax max (°C)", format=".0f"),
        ],
    )
    # Rabat, Casablanca, Meknès et Fès sont serrés : leurs étiquettes partent dans des directions différentes.
    west, below, above = ["Rabat", "Casablanca"], ["Meknès"], ["Fès"]
    crowded = west + below + above

    def label(cities: list[str], **kw) -> alt.Chart:
        keep = alt.FieldOneOfPredicate(field="city_name", oneOf=cities or crowded)
        chart = pts.transform_filter(keep if cities else ~keep)
        return chart.mark_text(fontSize=11, color="#1F2430", **kw).encode(text="city_name:N")

    names = (
        label([], align="left", dx=9, dy=-2)
        + label(west, align="right", dx=-9, dy=-2)
        + label(below, align="left", dx=8, dy=10)
        + label(above, align="left", dx=8, dy=-10)
    )
    # Une seule projection pour toutes les couches, sinon villes et contour ne se superposent pas.
    return (land + dots + names).project(type="mercator").properties(height=470)


st.set_page_config(page_title="Chergui — vent chaud au Maroc", page_icon="🌬️", layout="wide")

st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Noto+Naskh+Arabic:wght@400;600&display=swap');
    .ar { direction: rtl; text-align: right; font-family: 'Noto Naskh Arabic', serif; font-size: 1.12rem;
          line-height: 1.9; }
    .bulletin { background: #F3F1EE; border-radius: 10px; padding: 1rem 1.2rem; min-height: 9rem; }
    .muted { color: #5B616E; font-size: .88rem; }
    h1 .ar-title { font-family: 'Noto Naskh Arabic', serif; font-weight: 600; color: #B4441B; margin-left: .4rem; }
    </style>
    """,
    unsafe_allow_html=True,
)

GITHUB = "https://github.com/SouleymaneDiallo04/chergui-platform"

st.markdown('<h1>Chergui <span class="ar-title">الشركي</span></h1>', unsafe_allow_html=True)
st.markdown(
    '<p class="muted">Vent chaud et très sec venu de l\'intérieur des terres. Douze villes marocaines, '
    "observations ERA5 depuis 2015, prévision du jour, probabilité calculée par un modèle "
    f'et bulletin vérifié chiffre par chiffre. <a href="{GITHUB}">Code source</a>.</p>',
    unsafe_allow_html=True,
)

issued_on = data.latest_issue()
tab_now, tab_history, tab_model, tab_ops = st.tabs(
    ["Les jours à venir", "Historique 2015-2026", "Le modèle", "Coulisses"]
)

# --- les jours à venir -------------------------------------------------------------------------
with tab_now:
    if issued_on is None:
        st.info("Aucune prévision enregistrée pour l'instant : la première arrive avec le prochain passage quotidien.")
    else:
        out = data.outlook(issued_on)
        st.caption(f"Prévision émise le {pd.Timestamp(issued_on):%d/%m/%Y}.")

        b = data.bulletin(issued_on)
        if not b.empty:
            r = b.iloc[0]
            col_fr, col_ar = st.columns(2)
            col_fr.markdown(f'<div class="bulletin">{r.text_fr}</div>', unsafe_allow_html=True)
            col_ar.markdown(f'<div class="bulletin ar">{r.text_ar}</div>', unsafe_allow_html=True)
            how = (
                f"Rédigé par {r.llm_model} ; chaque nombre a été comparé aux données."
                if r.source == "mistral"
                else "Bulletin produit sans modèle de langage (phrases fixes remplies avec les données)."
            )
            st.markdown(f'<p class="muted">{how}</p>', unsafe_allow_html=True)

        risk = (
            out[out["lead_days"].between(1, 3)]
            .groupby(["city_name", "city_name_ar", "latitude", "longitude"], as_index=False)
            .agg(p=("ml_probability", "max"), rule=("nwp_rule_chergui", "max"), tmax=("tmax_c", "max"))
        )
        risk["p"] = risk["p"].fillna(0.0)
        risk["label"] = risk.apply(
            lambda r: (
                f"{r.city_name} — probabilité max {r.p:.0%}, tmax max {r.tmax:.0f} °C"
                + (" — Chergui selon la prévision" if r.rule else "")
            ),
            axis=1,
        )
        col_map, col_tab = st.columns([5, 6])
        with col_map:
            st.altair_chart(risk_map(risk), use_container_width=True)
            st.markdown(
                '<p class="muted">Taille et couleur : probabilité la plus haute de J+1 à J+3. '
                "Contour noir : la prévision numérique remplit déjà les trois critères.</p>",
                unsafe_allow_html=True,
            )
        with col_tab:
            grid = out[out["lead_days"] >= 1].copy()
            days = pd.to_datetime(grid["day"])
            grid["jour"] = [f"{DAYS_FR[d.weekday()]} {d.day}" for d in days]
            grid["marque"] = grid["nwp_rule_chergui"].map({True: "C", False: ""})
            base = alt.Chart(grid).encode(
                x=alt.X("jour:O", sort=None, title=None, axis=alt.Axis(labelAngle=0)),
                y=alt.Y("city_name:N", title=None, sort="ascending"),
            )
            heat = base.mark_rect(cornerRadius=3).encode(
                color=alt.Color(
                    "tmax_anomaly_c:Q",
                    title="écart à la normale (°C)",
                    scale=alt.Scale(domain=[-8, 0, 8], range=["#2F5D8A", "#F4F3F1", "#B4441B"], clamp=True),
                ),
                tooltip=[
                    alt.Tooltip("city_name:N", title="ville"),
                    alt.Tooltip("day:T", title="jour", format="%d/%m"),
                    alt.Tooltip("tmax_c:Q", title="tmax (°C)", format=".1f"),
                    alt.Tooltip("tmax_anomaly_c:Q", title="écart (°C)", format="+.1f"),
                    alt.Tooltip("rh_min_pct:Q", title="humidité min (%)"),
                    alt.Tooltip("ml_probability:Q", title="probabilité du modèle", format=".0%"),
                ],
            )
            ink = alt.condition("abs(datum.tmax_anomaly_c) > 5.5", alt.value("#FFFFFF"), alt.value("#1F2430"))
            temp = base.mark_text(fontSize=11).encode(text=alt.Text("tmax_c:Q", format=".0f"), color=ink)
            flag = base.mark_text(fontSize=10, fontWeight="bold", dy=-11).encode(text="marque:N", color=ink)
            st.altair_chart((heat + temp + flag).properties(height=430), use_container_width=True)
            st.markdown(
                '<p class="muted">Température maximale prévue (°C) sur fond d\'écart à la normale de la ville. '
                "« C » : les trois critères du Chergui sont réunis dans la prévision.</p>",
                unsafe_allow_html=True,
            )

        probs = out[out["ml_probability"].notna()].pivot_table(
            index="city_name", columns="lead_days", values="ml_probability"
        )
        if not probs.empty:
            probs.columns = [f"J+{c}" for c in probs.columns]
            st.subheader("Probabilité d'un jour de Chergui, selon le modèle")
            st.dataframe(probs.style.format("{:.1%}"), use_container_width=True)

# --- historique ----------------------------------------------------------------------------------
with tab_history:
    m = data.monthly()
    cities = sorted(m["city_name"].unique())
    choice = st.multiselect("Villes", cities, default=cities)
    sel = m[m["city_name"].isin(choice)]

    k1, k2, k3 = st.columns(3)
    k1.metric("Jours de Chergui", f"{int(sel['n_chergui_days'].sum()):,}".replace(",", " "))
    k2.metric("Jours observés", f"{int(sel['n_days_measured'].sum()):,}".replace(",", " "))
    record = sel.loc[sel["max_tmax_c"].idxmax()] if not sel.empty else None
    if record is not None:
        k3.metric(
            "Température la plus haute",
            f"{record.max_tmax_c:.1f} °C",
            f"{record.city_name}, {record.month_name} {record.year}",
            delta_color="off",
        )

    cal = sel.groupby(["year", "month", "month_name"], as_index=False)["n_chergui_days"].sum()
    st.altair_chart(
        alt.Chart(cal)
        .mark_rect(cornerRadius=2)
        .encode(
            x=alt.X(
                "month:O",
                title=None,
                axis=alt.Axis(
                    labelExpr="['','jan','fév','mar','avr','mai','juin','juil','août','sep','oct','nov','déc'][datum.value]",
                    labelAngle=0,
                ),
            ),
            y=alt.Y("year:O", title=None),
            color=alt.Color("n_chergui_days:Q", title="jours de Chergui", scale=alt.Scale(scheme="orangered")),
            tooltip=[
                alt.Tooltip("month_name:N", title="mois"),
                alt.Tooltip("year:O", title="année"),
                alt.Tooltip("n_chergui_days:Q", title="jours de Chergui"),
            ],
        )
        .properties(height=340, title="Jours de Chergui par mois, toutes villes choisies"),
        use_container_width=True,
    )

    by_city = sel.groupby(["city_name", "exposure"], as_index=False)["n_chergui_days"].sum()
    st.altair_chart(
        alt.Chart(by_city)
        .mark_bar(cornerRadiusEnd=4, height=16)
        .encode(
            x=alt.X("n_chergui_days:Q", title="jours de Chergui depuis 2015"),
            y=alt.Y("city_name:N", sort="-x", title=None),
            color=alt.Color(
                "exposure:N", title=None, scale=alt.Scale(domain=["côte", "intérieur"], range=["#B4441B", "#6B7280"])
            ),
            tooltip=["city_name", "exposure", "n_chergui_days"],
        )
        .properties(height=360, title="La côte atlantique est la plus touchée : le vent y descend des terres"),
        use_container_width=True,
    )
    st.subheader("Épisodes les plus marqués")
    st.dataframe(data.episodes(), use_container_width=True, hide_index=True)

# --- le modèle -------------------------------------------------------------------------------------
with tab_model:
    card = data.champion_card()
    st.markdown(
        "Le modèle estime la probabilité qu'un jour soit un jour de Chergui, une à trois journées "
        "à l'avance, à partir des conditions du jour dans la ville et dans tout le pays. "
        "Il a été évalué sur 2025-2026, des années qu'il n'a jamais vues."
    )
    if card:
        m = card["metrics"]
        rows = []
        for h in (1, 2, 3):
            rows.append(
                {
                    "échéance": f"J+{h}",
                    "gain de Brier vs climatologie": m.get(f"test_bss_h{h}"),
                    "gain de Brier, persistance": m.get(f"test_persistence_bss_h{h}"),
                    "PR-AUC": m.get(f"test_pr_auc_h{h}"),
                    "PR-AUC, climatologie": m.get(f"test_climatology_pr_auc_h{h}"),
                    "rappel des alertes": m.get(f"test_recall_h{h}"),
                    "précision des alertes": m.get(f"test_precision_h{h}"),
                }
            )
        st.dataframe(pd.DataFrame(rows).style.format(precision=3), use_container_width=True, hide_index=True)
        st.markdown(
            f'<p class="muted">Champion : version {card["model_version"]}, promu le {card["promoted_at"][:10]}. '
            "Au-delà d'un jour, les observations seules ne suffisent plus : c'est la prévision numérique "
            "qui prend le relais.</p>",
            unsafe_allow_html=True,
        )
    st.subheader("Vérification en conditions réelles")
    skill = data.forecast_skill()
    if skill.empty:
        st.info(
            "Les annonces sont confrontées aux observations ERA5 environ 6 jours après le jour visé : "
            "les premiers résultats arrivent une semaine après la mise en service."
        )
    else:
        st.dataframe(skill, use_container_width=True, hide_index=True)
    d = data.drift()
    if not d.empty:
        r = d.iloc[0]
        st.markdown(
            f"Dérive des données (PSI max sur {r.n_live_rows} situations) : **{r.max_psi:.2f}**"
            + (f" — variables en dérive : {', '.join(r.drifted)}" if r.drifted else " — aucune variable en dérive.")
        )

# --- coulisses ---------------------------------------------------------------------------------------
with tab_ops:
    st.markdown(
        "Chaque jour : ingestion ERA5 et prévision Open-Meteo, entrepôt dbt et ses tests, probabilités du "
        "modèle, vérification des annonces passées, bulletin. Une étape qui échoue arrête la suite."
    )
    st.subheader("Dernières exécutions de l'ingestion")
    st.dataframe(data.runs(), use_container_width=True, hide_index=True)
    st.markdown(
        '<p class="muted">Données : Open-Meteo (ERA5, Copernicus), licence CC BY 4.0.</p>', unsafe_allow_html=True
    )
