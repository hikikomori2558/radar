"""8 обязательных клинических юнит-тестов интерпретатора
КР Минздрава РФ / RUSSCO / CIViC (RUO) — Спецификация, Фаза 7.5.

Каждый тест собирает сэмпл-контекст (варианты / CNV / слияния / глобальные
маркеры) и проверяет срабатывание конкретных правил трёхуровневого роутера.
"""
import pytest

from backend import minzdrav_onco_interpreter as mi


def make_sample(sample_id, cancer_type, *, variants=(), cnvs=(), fusions=(),
                tmb=5.0, tmb_status="TMB-L", msi="MSS", hrd="HRP"):
    return ({"sample_id": sample_id, "cancer_type": cancer_type,
             "cancer_type_ru": cancer_type, "tmb": tmb,
             "tmb_status": tmb_status, "msi_status": msi,
             "hrd_status": hrd},
            list(variants), list(cnvs), list(fusions))


def missense(gene, pos, mut, hgvsp=None):
    return {"gene": gene, "aa_pos": pos, "wt_aa": "X", "mut_aa": mut,
            "variant_class": "missense", "hgvsp": hgvsp or f"p.X{pos}{mut}",
            "is_driver": 1, "is_hotspot": 1}


# ---------------------------------------------------------------------------
# Тест 1 (Солидная — НМРЛ + приобретённая резистентность)
# ---------------------------------------------------------------------------
def test_1_luad_egfr_t790m_resistance():
    s, v, c, f = make_sample("LUAD-T790M", "LUAD", variants=[
        missense("EGFR", 858, "R", "p.L858R"),
        missense("EGFR", 790, "M", "p.T790M"),
    ])
    card = mi.interpret_sample(s, v, c, f)
    # алерт резистентности к ИТК EGFR 1–2 пок.
    alerts = [a for a in card["resistance_alerts"] if a["gene"].upper() == "EGFR"]
    assert alerts, "должен сработать алерт T790M"
    assert any("ИТК EGFR 1–2" in a["compromised_class"] for a in alerts)
    # чувствительность к осимертинибу
    sens = card["sensitivity_matches"] + card["resistance_alerts"]
    assert any("осимертиниб" in str(x) for x in sens)
    assert card["highest_escat"].startswith("I")


# ---------------------------------------------------------------------------
# Тест 2 (Солидная — КРР + первичная резистентность)
# ---------------------------------------------------------------------------
def test_2_crc_kras_g12d_anti_egfr_resistance():
    s, v, c, f = make_sample("CRC-G12D", "COAD", variants=[
        missense("KRAS", 12, "D", "p.G12D"),
    ])
    card = mi.interpret_sample(s, v, c, f)
    alerts = card["resistance_alerts"]
    assert any("-EGFR" in a["compromised_class"] for a in alerts), \
        "обязателен алерт первичной резистентности к анти-EGFR (цетуоксимаб/панитумумаб)"
    assert any("12" in str(a["biomarker"]) or a["gene"] == "KRAS/NRAS"
               for a in alerts)


# ---------------------------------------------------------------------------
# Тест 3 (Солидная — КРР + тканевой контекст BRAF)
# ---------------------------------------------------------------------------
def test_3_crc_braf_v600e_colorectal_context():
    s, v, c, f = make_sample("CRC-BRAF", "COAD", variants=[
        missense("BRAF", 600, "E", "p.V600E"),
    ])
    card = mi.interpret_sample(s, v, c, f)
    braf_rules = [x for x in card["sensitivity_matches"]
                  if x["gene"].upper() == "BRAF"]
    assert braf_rules, "BRAF V600E должен попасть в карточку"
    # КРР-специфичная комбинация (энкорафениб + анти-EGFR), НЕ слепая схема меланомы
    assert any("энкорафениб" in str(x["drugs_ru"]) for x in braf_rules)
    assert any("КРР" in (x["note_ru"] or "") or
               "неэффективны" in (x["note_ru"] or "") for x in braf_rules), \
        "обязательна тканевая оговорка про неэффективность моно-анти-EGFR при КРР"


# ---------------------------------------------------------------------------
# Тест 4 (Солидная — РМЖ + гормонорезистентность + HRD)
# ---------------------------------------------------------------------------
def test_4_brca_esr1_breast_cancer_ai_resistance_parp():
    s, v, c, f = make_sample("BRCA-ESR1", "BRCA", variants=[
        missense("ESR1", 538, "G", "p.D538G"),
        {"gene": "BRCA2", "aa_pos": 1982, "wt_aa": "S", "mut_aa": "",
         "variant_class": "frameshift", "hgvsp": "p.S1982Rfs*22",
         "is_driver": 1, "is_hotspot": 0},
    ], hrd="HRD+")
    card = mi.interpret_sample(s, v, c, f)
    # алерт резистентности к ингибиторам ароматазы
    assert any("ароматазы" in a["compromised_class"].lower()
               for a in card["resistance_alerts"]), \
        "ESR1 D538G -> резистентность к ингибиторам ароматазы"
    # чувствительность к PARP-ингибиторам
    sens = card["sensitivity_matches"]
    assert any("PARP" in x["therapy_class"] or
               "олапариб" in str(x["drugs_ru"]) for x in sens), \
        "BRCA2 truncating / HRD+ -> PARP-ингибиторы"


# ---------------------------------------------------------------------------
# Тест 5 (Тканенезависимый Уровень 1 — NTRK + MSI-H)
# ---------------------------------------------------------------------------
def test_5_tumor_agnostic_ntrk_and_msi():
    s, v, c, f = make_sample("RARE-NTRK", "OTHER",
                             fusions=[{"gene_5p": "ETV6", "gene_3p": "NTRK3",
                                       "chrom_5p": "chr12", "chrom_3p": "chr15",
                                       "fusion_name": "ETV6-NTRK3"}],
                             msi="MSI-H/dMMR", tmb_status="TMB-H")
    card = mi.interpret_sample(s, v, c, f)
    agnostic = [x for x in card["sensitivity_matches"]
                if str(x["router_tier"]).startswith("1")]
    therapies = " | ".join(x["therapy_class"] for x in agnostic)
    drugs = str(agnostic)
    # оба тканенезависимых правила сработали
    assert "TRK" in drugs or "энтректиниб" in drugs or "ларотректиниб" in drugs
    assert "PD-1" in therapies
    assert card["highest_escat"].startswith("I")


# ---------------------------------------------------------------------------
# Тест 6 (Онкогематология — ОМЛ)
# ---------------------------------------------------------------------------
def test_6_aml_flt3_idh1():
    s, v, c, f = make_sample("AML-FLT3-IDH1", "LAML", variants=[
        missense("FLT3", 835, "Y", "p.D835Y"),
        missense("IDH1", 132, "H", "p.R132H"),
    ])
    card = mi.interpret_sample(s, v, c, f)
    drugs = str(card["sensitivity_matches"])
    assert "мидостаурин" in drugs or "гилтеритиниб" in drugs, "ИТК FLT3"
    assert "ивосидениб" in drugs, "ингибитор IDH1"


# ---------------------------------------------------------------------------
# Тест 7 (Онкогематология — ХМЛ + резистентность T315I)
# ---------------------------------------------------------------------------
def test_7_cml_t315i_ponatinib():
    s, v, c, f = make_sample("CML-T315I", "CML",
                             fusions=[{"gene_5p": "BCR", "gene_3p": "ABL1",
                                       "chrom_5p": "chr22", "chrom_3p": "chr9",
                                       "fusion_name": "BCR-ABL1"}],
                             variants=[missense("ABL1", 315, "I", "p.T315I")])
    card = mi.interpret_sample(s, v, c, f)
    # сенситивность: BCR-ABL1 -> ИТК 1 пок.
    assert any("иматиниб" in str(x["drugs_ru"])
               for x in card["sensitivity_matches"])
    # алерт резистентности к ИТК 1–2 пок. + понатиниб/асциминиб
    alerts = [a for a in card["resistance_alerts"] if "ABL1" in a["gene"]]
    assert alerts and any(
        "понатиниб" in a["alternative_note_ru"] or
        "асциминиб" in a["alternative_note_ru"] for a in alerts)


# ---------------------------------------------------------------------------
# Тест 8 (Онкогематология — ХЛЛ + резистентность BTK C481S)
# ---------------------------------------------------------------------------
def test_8_cll_btk_c481s():
    s, v, c, f = make_sample("CLL-BTK", "CLL", variants=[
        missense("BTK", 481, "S", "p.C481S"),
    ])
    card = mi.interpret_sample(s, v, c, f)
    alerts = [a for a in card["resistance_alerts"] if a["gene"].upper() == "BTK"]
    assert alerts, "BTK C481S -> алерт резистентности"
    assert any("ковалент" in a["compromised_class"].lower() for a in alerts)
    assert any("пиртобрутиниб" in a["alternative_note_ru"] or
               "венетоклакс" in a["alternative_note_ru"] for a in alerts)


# ---------------------------------------------------------------------------
# Бонусные проверки контрактов карточки (RUO)
# ---------------------------------------------------------------------------
def test_card_structure_ruo():
    s, v, c, f = make_sample("STRUCT", "LUAD", variants=[
        missense("EGFR", 858, "R", "p.L858R")])
    card = mi.interpret_sample(s, v, c, f)
    for key in ("highest_escat", "biomarkers_summary", "sensitivity_matches",
                "resistance_alerts", "civic_fallback_items", "ruo"):
        assert key in card, key
    ruo = card["ruo"]
    assert ruo["disclaimer"].startswith("Информационно-аналитический модуль (RUO)")
    assert "консилиум" in ruo["disclaimer"] or "консилиум" in ruo["confirm_note"]


def test_kb_summary_valid():
    kb = mi.kb_summary()
    assert kb["n_tumor_agnostic"] >= 7
    assert kb["n_nosology_rules"] >= 50
    assert kb["meta"]["ruo_disclaimer"]
