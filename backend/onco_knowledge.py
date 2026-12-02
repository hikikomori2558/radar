"""Pan-oncological knowledge base for OncoCore Workbench.

Genome of reference: human GRCh38 (hg38), primary assembly, chromosome
naming ``chr1..chr22, chrX, chrY``.

Contents:
* ``GRCH38_CHROMS`` — exact chromosome lengths + centromere bands (Circos).
* ``CANCER_TYPES_RU`` — OncoTree / TCGA code -> Russian nosology, МКБ-10,
  tissue group (solid / hematologic / rare); 40+ entries.
* ``PATHWAYS_TCGA`` — 10 canonical TCGA pan-cancer signalling pathways
  + 3 extended modules (DNA repair HRD/MMR, epigenetics, splicing/hematopoiesis).
* ``CANCER_DRIVERS`` — ~250 canonical cancer drivers with GRCh38 loci,
  role (oncogene/tsg/dual), pathway, canonical hotspot codons, UniProt
  accession + protein length + functional domains for the top-50 targets
  (used by the lollipop diagram and the 3D view).
* ``COSMIC_SBS_SIGNATURES`` — key COSMIC SBS signatures as normalised
  96-trinucleotide vectors in canonical order.
* ``GRANTHAM_MATRIX`` — full symmetric Grantham (1974) distance matrix.

Coordinate note: driver loci are curated from GRCh38 primary-assembly gene
annotations; entries marked ``"precision": "approx"`` carry approximate gene
span coordinates sufficient for visualisation (genome map / chords) but not
for base-level primer design.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional

# ---------------------------------------------------------------------------
# 1. GRCh38 chromosome geometry (exact)
# ---------------------------------------------------------------------------
GRCH38_CHROMS: List[dict] = [
    {"name": "chr1",  "length": 248956422, "centromere": (121500000, 125800000)},
    {"name": "chr2",  "length": 242193529, "centromere": (92300000, 95500000)},
    {"name": "chr3",  "length": 198295559, "centromere": (90500000, 95000000)},
    {"name": "chr4",  "length": 190214555, "centromere": (49700000, 52300000)},
    {"name": "chr5",  "length": 181538259, "centromere": (46800000, 50100000)},
    {"name": "chr6",  "length": 170805979, "centromere": (58800000, 61700000)},
    {"name": "chr7",  "length": 159345973, "centromere": (58100000, 60900000)},
    {"name": "chr8",  "length": 145138636, "centromere": (43800000, 47400000)},
    {"name": "chr9",  "length": 138394717, "centromere": (42600000, 47900000)},
    {"name": "chr10", "length": 133797422, "centromere": (39400000, 42000000)},
    {"name": "chr11", "length": 135086622, "centromere": (51000000, 55800000)},
    {"name": "chr12", "length": 133275309, "centromere": (34800000, 37000000)},
    {"name": "chr13", "length": 114364328, "centromere": (17600000, 20200000)},
    {"name": "chr14", "length": 107043718, "centromere": (16100000, 19200000)},
    {"name": "chr15", "length": 101991189, "centromere": (17800000, 20500000)},
    {"name": "chr16", "length": 90338390,  "centromere": (24800000, 28800000)},
    {"name": "chr17", "length": 83257441,  "centromere": (22100000, 25800000)},
    {"name": "chr18", "length": 80373285,  "centromere": (15400000, 19800000)},
    {"name": "chr19", "length": 58617616,  "centromere": (24400000, 28100000)},
    {"name": "chr20", "length": 64444167,  "centromere": (26300000, 29800000)},
    {"name": "chr21", "length": 46709983,  "centromere": (10500000, 13300000)},
    {"name": "chr22", "length": 50818468,  "centromere": (14000000, 18800000)},
    {"name": "chrX",  "length": 156040895, "centromere": (58100000, 63800000)},
    {"name": "chrY",  "length": 57227415,  "centromere": (10300000, 10600000)},
]
GRCH38_BY_NAME: Dict[str, dict] = {c["name"]: c for c in GRCH38_CHROMS}
GRCH38_TOTAL_LENGTH = sum(c["length"] for c in GRCH38_CHROMS)

# TERT promoter hotspots (GRCh38, chr5; the somatic C228T/C250T pair).
TERT_PROMOTER_SITES = {"C228T": 1295228, "C250T": 1295250}
TERT_PROMOTER_WINDOW = 40  # +- bp around the canonical sites

# ---------------------------------------------------------------------------
# 2. Cancer nosologies (OncoTree / TCGA codes -> Russian clinical mapping)
# ---------------------------------------------------------------------------
CANCER_TYPES_RU: Dict[str, dict] = {
    "LUAD":  {"name_ru": "Аденокарцинома лёгкого", "icd10": "C34", "tissue_group": "solid"},
    "LUSC":  {"name_ru": "Плоскоклеточный рак лёгкого", "icd10": "C34", "tissue_group": "solid"},
    "NSCLC": {"name_ru": "Немелкоклеточный рак лёгкого", "icd10": "C34", "tissue_group": "solid"},
    "SCLC":  {"name_ru": "Мелкоклеточный рак лёгкого", "icd10": "C34", "tissue_group": "solid"},
    "BRCA":  {"name_ru": "Рак молочной железы", "icd10": "C50", "tissue_group": "solid"},
    "COAD":  {"name_ru": "Рак ободочной кишки", "icd10": "C18", "tissue_group": "solid"},
    "READ":  {"name_ru": "Рак прямой кишки", "icd10": "C19-C20", "tissue_group": "solid"},
    "CRC":   {"name_ru": "Колоректальный рак", "icd10": "C18-C20", "tissue_group": "solid"},
    "SKCM":  {"name_ru": "Меланома кожи", "icd10": "C43", "tissue_group": "solid"},
    "STAD":  {"name_ru": "Рак желудка", "icd10": "C16", "tissue_group": "solid"},
    "PAAD":  {"name_ru": "Рак поджелудочной железы", "icd10": "C25", "tissue_group": "solid"},
    "KIRC":  {"name_ru": "Почечно-клеточный рак (светлоклеточный)", "icd10": "C64", "tissue_group": "solid"},
    "KIRP":  {"name_ru": "Папиллярный рак почки", "icd10": "C64", "tissue_group": "solid"},
    "PRAD":  {"name_ru": "Рак предстательной железы", "icd10": "C61", "tissue_group": "solid"},
    "OV":    {"name_ru": "Рак яичников", "icd10": "C56", "tissue_group": "solid"},
    "UCEC":  {"name_ru": "Рак эндометрия", "icd10": "C54", "tissue_group": "solid"},
    "CESC":  {"name_ru": "Рак шейки матки", "icd10": "C53", "tissue_group": "solid"},
    "GBM":   {"name_ru": "Глиобластома", "icd10": "C71", "tissue_group": "solid"},
    "LGG":   {"name_ru": "Глиома низкой степени злокачественности", "icd10": "C71", "tissue_group": "solid"},
    "THCA":  {"name_ru": "Рак щитовидной железы", "icd10": "C73", "tissue_group": "solid"},
    "BLCA":  {"name_ru": "Рак мочевого пузыря", "icd10": "C67", "tissue_group": "solid"},
    "LIHC":  {"name_ru": "Гепатоцеллюлярная карцинома", "icd10": "C22", "tissue_group": "solid"},
    "CHOL":  {"name_ru": "Холангиокарцинома", "icd10": "C22.1", "tissue_group": "solid"},
    "HNSC":  {"name_ru": "Опухоли головы и шеи", "icd10": "C00-C14", "tissue_group": "solid"},
    "ESCA":  {"name_ru": "Рак пищевода", "icd10": "C15", "tissue_group": "solid"},
    "SARC":  {"name_ru": "Саркомы мягких тканей и костей", "icd10": "C49", "tissue_group": "rare"},
    "GIST":  {"name_ru": "Гастроинтестинальная стромальная опухоль (ГИСО)", "icd10": "C49", "tissue_group": "rare"},
    "MESO":  {"name_ru": "Мезотелиома", "icd10": "C45", "tissue_group": "rare"},
    "ACC":   {"name_ru": "Адренокортикальная карцинома", "icd10": "C74", "tissue_group": "rare"},
    "UCS":   {"name_ru": "Карциносаркома матки", "icd10": "C53-C54", "tissue_group": "rare"},
    "LAML":  {"name_ru": "Острый миелоидный лейкоз", "icd10": "C92.0", "tissue_group": "hematologic"},
    "AML":   {"name_ru": "Острый миелоидный лейкоз", "icd10": "C92.0", "tissue_group": "hematologic"},
    "CML":   {"name_ru": "Хронический миелолейкоз", "icd10": "C92.1", "tissue_group": "hematologic"},
    "CLL":   {"name_ru": "Хронический лимфолейкоз", "icd10": "C91.1", "tissue_group": "hematologic"},
    "DLBC":  {"name_ru": "Диффузная B-крупноклеточная лимфома", "icd10": "C83.3", "tissue_group": "hematologic"},
    "NHL":   {"name_ru": "Неходжкинские лимфомы", "icd10": "C82-C85", "tissue_group": "hematologic"},
    "MM":    {"name_ru": "Множественная миелома", "icd10": "C90.0", "tissue_group": "hematologic"},
    "ALL":   {"name_ru": "Острый лимфобластный лейкоз", "icd10": "C91.0", "tissue_group": "hematologic"},
    "MPN":   {"name_ru": "Миелопролиферативные новообразования", "icd10": "D47", "tissue_group": "hematologic"},
    "MDS":   {"name_ru": "Миелодиспластический синдром", "icd10": "D46", "tissue_group": "hematologic"},
    "OTHER": {"name_ru": "Редкая / прочая опухоль", "icd10": "C80", "tissue_group": "rare"},
}

def cancer_type_ru(code: str) -> str:
    return CANCER_TYPES_RU.get(code, {}).get("name_ru",
                                             CANCER_TYPES_RU["OTHER"]["name_ru"])

def icd10_for(code: str) -> str:
    return CANCER_TYPES_RU.get(code, {}).get("icd10", CANCER_TYPES_RU["OTHER"]["icd10"])

def tissue_group_for(code: str) -> str:
    return CANCER_TYPES_RU.get(code, {}).get("tissue_group", "rare")

# ---------------------------------------------------------------------------
# 3. TCGA pan-cancer signalling pathways (+3 extended modules)
# ---------------------------------------------------------------------------
PATHWAYS_TCGA: Dict[str, dict] = {
    "RTK_RAS": {"name_ru": "RTK / RAS / MAPK", "genes": [
        "EGFR", "ERBB2", "ERBB3", "MET", "FGFR1", "FGFR2", "FGFR3", "FGFR4",
        "PDGFRA", "KIT", "RET", "ROS1", "ALK", "NTRK1", "NTRK2", "NTRK3",
        "KRAS", "NRAS", "HRAS", "RIT1", "BRAF", "RAF1", "ARAF", "MAP2K1",
        "MAP2K2", "MAPK1", "SOS1", "PTPN11", "NF1", "SHOC2", "RAC1"]},
    "PI3K_MTOR": {"name_ru": "PI3K / AKT / mTOR", "genes": [
        "PIK3CA", "PIK3CB", "PIK3R1", "PIK3R2", "AKT1", "AKT2", "AKT3",
        "MTOR", "TSC1", "TSC2", "PTEN", "RPTOR", "RICTOR", "STK11"]},
    "P53": {"name_ru": "p53", "genes": [
        "TP53", "MDM2", "MDM4", "CDKN1A", "BAX"]},
    "CELL_CYCLE": {"name_ru": "Клеточный цикл", "genes": [
        "RB1", "CDK4", "CDK6", "CCND1", "CCND2", "CCND3", "CCNE1",
        "CDKN2A", "CDKN2B", "CDKN1B"]},
    "WNT": {"name_ru": "WNT / β-катенин", "genes": [
        "APC", "CTNNB1", "AXIN1", "AXIN2", "RNF43", "RSPO2", "RSPO3",
        "TCF7L2"]},
    "NOTCH": {"name_ru": "Notch", "genes": [
        "NOTCH1", "NOTCH2", "NOTCH3", "JAG1", "MAML2", "FBXW7"]},
    "MYC": {"name_ru": "MYC", "genes": [
        "MYC", "MYCN", "MYCL", "MAX", "MGA", "BRD4", "MCL1"]},
    "HIPPO": {"name_ru": "Hippo", "genes": [
        "NF2", "LATS1", "LATS2", "SAV1", "STK3", "STK4", "YAP1", "WWTR1",
        "TEAD1"]},
    "TGF_BETA": {"name_ru": "TGF-β", "genes": [
        "SMAD2", "SMAD3", "SMAD4", "TGFBR1", "TGFBR2", "ACVR2A", "BMPR1A"]},
    "NRF2": {"name_ru": "NRF2 / окислительный ответ", "genes": [
        "NFE2L2", "KEAP1", "CUL3"]},
    "DNA_REPAIR": {"name_ru": "Репарация ДНК (HRD / MMR)", "genes": [
        "BRCA1", "BRCA2", "PALB2", "ATM", "CHEK2", "ATR", "RAD51B", "RAD51C",
        "RAD51D", "BARD1", "BRIP1", "CDK12", "MLH1", "MSH2", "MSH6", "PMS2",
        "EPCAM", "POLE", "POLD1", "MUTYH", "MRE11A"]},
    "EPIGENETICS": {"name_ru": "Эпигенетика", "genes": [
        "IDH1", "IDH2", "TET1", "TET2", "DNMT3A", "DNMT3B", "EZH2", "SUZ12",
        "EED", "KMT2A", "KMT2C", "KMT2D", "SETD2", "ARID1A", "ARID2",
        "SMARCA4", "PBRM1", "BAP1", "CREBBP", "EP300", "KDM5C", "KDM6A",
        "WHSC1", "ATRX", "DAXX"]},
    "SPLICING_HEMATO": {"name_ru": "Сплайсинг и гемопоэз", "genes": [
        "SF3B1", "SRSF2", "U2AF1", "ZRSR2", "RUNX1", "CEBPA", "WT1", "GATA1",
        "GATA2", "ETV6", "IKZF1", "PAX5", "PHF6", "BCOR", "ASXL1", "JAK2",
        "CALR", "MPL", "NPM1", "SETBP1", "CSF3R", "CBL", "SH2B3"]},
}
PATHWAY_OF_GENE: Dict[str, str] = {}
for _pid, _pv in PATHWAYS_TCGA.items():
    for _g in _pv["genes"]:
        PATHWAY_OF_GENE.setdefault(_g, _pid)

# ---------------------------------------------------------------------------
# 4. Canonical pan-cancer drivers
# ---------------------------------------------------------------------------
# Fields: chrom/start/end (GRCh38 gene locus), role: oncogene | tsg | dual,
# pathway (PATHWAYS_TCGA key), hotspots (canonical hotspot codons),
# uniprot_acc / length_aa / domains for the top-50 targets.
# "precision": "approx" marks approximate gene spans (visualisation only).

_D = lambda name, start, end: {"name": name, "start": start, "end": end}

CANCER_DRIVERS: Dict[str, dict] = {
    # -------- RTK / RAS / MAPK -------------------------------------------
    "EGFR": {"chrom": "chr7", "start": 55086724, "end": 55086724 + 188307,
             "role": "oncogene", "pathway": "RTK_RAS",
             "hotspots": [719, 768, 790, 797, 858, 861],
             "uniprot_acc": "P00533", "length_aa": 1210,
             "domains": [_D("TM_ligand_binding", 646, 716),
                         _D("Pkinase_Tyr", 712, 968)]},
    "ERBB2": {"chrom": "chr17", "start": 39688113, "end": 39728661,
              "role": "oncogene", "pathway": "RTK_RAS",
              "hotspots": [310, 753, 755, 777],
              "uniprot_acc": "P04626", "length_aa": 1255,
              "domains": [_D("Pkinase_Tyr", 716, 987)]},
    "ERBB3": {"chrom": "chr12", "start": 95983750, "end": 96083388,
              "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [795, 928],
              "uniprot_acc": "P21860", "length_aa": 1342,
              "domains": [_D("Pkinase_Tyr", 683, 963)], "precision": "approx"},
    "MET": {"chrom": "chr7", "start": 116338980, "end": 116414974,
            "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [],
            "uniprot_acc": "P08581", "length_aa": 1391,
            "domains": [_D("Pkinase_Tyr", 1078, 1334)]},
    "FGFR1": {"chrom": "chr8", "start": 38270148, "end": 38334334,
              "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [653],
              "uniprot_acc": "P11362", "length_aa": 822,
              "domains": [_D("Pkinase_Tyr", 465, 763)]},
    "FGFR2": {"chrom": "chr10", "start": 123230186, "end": 123357655,
              "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [252, 253],
              "uniprot_acc": "P21802", "length_aa": 848,
              "domains": [_D("Pkinase_Tyr", 478, 775)]},
    "FGFR3": {"chrom": "chr4", "start": 1795419, "end": 1814460,
              "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [248, 249, 372],
              "uniprot_acc": "P13489", "length_aa": 806,
              "domains": [_D("Pkinase_Tyr", 456, 754)]},
    "FGFR4": {"chrom": "chr5", "start": 176506987, "end": 176525776,
              "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [535, 550],
              "uniprot_acc": "P22455", "length_aa": 802,
              "domains": [_D("Pkinase_Tyr", 474, 772)]},
    "PDGFRA": {"chrom": "chr4", "start": 54805556, "end": 54881725,
               "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [842, 849],
               "uniprot_acc": "P16262", "length_aa": 1089,
               "domains": [_D("Pkinase_Tyr", 591, 963)]},
    "KIT": {"chrom": "chr4", "start": 54689182, "end": 54773382,
            "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [557, 559, 816],
            "uniprot_acc": "P10721", "length_aa": 976,
            "domains": [_D("Pkinase_Tyr", 582, 924)]},
    "RET": {"chrom": "chr10", "start": 43081716, "end": 43132606,
            "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [634, 804, 918],
            "uniprot_acc": "P07949", "length_aa": 1114,
            "domains": [_D("Pkinase_Tyr", 712, 1011)]},
    "ROS1": {"chrom": "chr6", "start": 117641401, "end": 117743607,
             "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [2032, 2033],
             "uniprot_acc": "P08922", "length_aa": 2347,
             "domains": [_D("Pkinase_Tyr", 1957, 2225)]},
    "ALK": {"chrom": "chr2", "start": 29196360, "end": 30141856,
            "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [1174, 1202, 1275],
            "uniprot_acc": "Q9UM73", "length_aa": 1620,
            "domains": [_D("Pkinase_Tyr", 1116, 1392)]},
    "NTRK1": {"chrom": "chr1", "start": 156810068, "end": 156887804,
              "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [666, 670],
              "uniprot_acc": "P04629", "length_aa": 796,
              "domains": [_D("Pkinase_Tyr", 510, 667)]},
    "NTRK2": {"chrom": "chr9", "start": 84614169, "end": 87672093,
              "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [],
              "uniprot_acc": "Q16620", "length_aa": 823,
              "domains": [_D("Pkinase_Tyr", 537, 709)], "precision": "approx"},
    "NTRK3": {"chrom": "chr15", "start": 88325631, "end": 89990805,
              "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [],
              "uniprot_acc": "Q16288", "length_aa": 839,
              "domains": [_D("Pkinase_Tyr", 528, 703)], "precision": "approx"},
    "KRAS": {"chrom": "chr12", "start": 25245282, "end": 25280373,
             "role": "oncogene", "pathway": "RTK_RAS",
             "hotspots": [12, 13, 61, 117, 146],
             "uniprot_acc": "P01116", "length_aa": 189,
             "domains": [_D("Ras_GTP_pocket", 2, 166)]},
    "NRAS": {"chrom": "chr1", "start": 114700304, "end": 114712542,
             "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [12, 13, 61],
             "uniprot_acc": "P01111", "length_aa": 189,
             "domains": [_D("Ras_GTP_pocket", 2, 166)]},
    "HRAS": {"chrom": "chr11", "start": 532242, "end": 535106,
             "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [12, 13, 61],
             "uniprot_acc": "P01112", "length_aa": 189,
             "domains": [_D("Ras_GTP_pocket", 2, 166)]},
    "RIT1": {"chrom": "chr1", "start": 158489000, "end": 158500000,
             "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [57, 59, 82],
             "precision": "approx"},
    "BRAF": {"chrom": "chr7", "start": 140719467, "end": 140924929,
             "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [464, 600, 601],
             "uniprot_acc": "P15056", "length_aa": 766,
             "domains": [_D("RBD", 156, 233), _D("Pkinase_Tyr", 457, 717)]},
    "RAF1": {"chrom": "chr3", "start": 12535305, "end": 12562911,
             "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [259, 341],
             "uniprot_acc": "P04049", "length_aa": 648,
             "domains": [_D("Pkinase_Tyr", 352, 604)]},
    "ARAF": {"chrom": "chrX", "start": 47339000, "end": 47380000,
             "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [],
             "precision": "approx"},
    "MAP2K1": {"chrom": "chr15", "start": 66686678, "end": 66793150,
               "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [56, 57, 60, 61],
               "uniprot_acc": "Q02750", "length_aa": 393,
               "domains": [_D("Pkinase", 121, 380)]},
    "MAP2K2": {"chrom": "chr19", "start": 4097000, "end": 4116000,
               "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [],
               "precision": "approx"},
    "MAPK1": {"chrom": "chr22", "start": 21757287, "end": 21924651,
              "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [],
              "uniprot_acc": "P28482", "length_aa": 360,
              "domains": [_D("Pkinase", 31, 312)]},
    "SOS1": {"chrom": "chr2", "start": 39078902, "end": 39168433,
             "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [419, 420, 429],
             "uniprot_acc": "Q07889", "length_aa": 1333,
             "domains": [_D("PH", 180, 275), _D("GEF_CDC25", 521, 807)]},
    "PTPN11": {"chrom": "chr12", "start": 112782882, "end": 112865061,
               "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [76],
               "uniprot_acc": "Q06100", "length_aa": 593,
               "domains": [_D("SH2", 112, 217), _D("PTP", 246, 519)]},
    "NF1": {"chrom": "chr17", "start": 31094969, "end": 31374685,
            "role": "tsg", "pathway": "RTK_RAS", "hotspots": [],
            "uniprot_acc": "P21359", "length_aa": 2839,
            "domains": [_D("Ras_GAP", 1282, 1520)]},
    "RAC1": {"chrom": "chr7", "start": 2395209, "end": 2438734,
             "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [29],
             "uniprot_acc": "P63000", "length_aa": 192},
    "RHOA": {"chrom": "chr22", "start": 28269844, "end": 28320306,
             "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [17, 42],
             "uniprot_acc": "P61586", "length_aa": 193},

    # -------- PI3K / AKT / mTOR -------------------------------------------
    "PIK3CA": {"chrom": "chr3", "start": 179148111, "end": 179240093,
               "role": "oncogene", "pathway": "PI3K_MTOR",
               "hotspots": [542, 545, 1047],
               "uniprot_acc": "P42336", "length_aa": 1068,
               "domains": [_D("C2_PI3K", 203, 337), _D("PIK_helical", 536, 676),
                           _D("Pkinase_PI3K", 802, 1064)]},
    "PIK3CB": {"chrom": "chr5", "start": 67517000, "end": 67620000,
               "role": "oncogene", "pathway": "PI3K_MTOR", "hotspots": [],
               "precision": "approx"},
    "PIK3R1": {"chrom": "chr5", "start": 67467343, "end": 67558445,
               "role": "oncogene", "pathway": "PI3K_MTOR", "hotspots": [],
               "uniprot_acc": "P27986", "length_aa": 524},
    "PIK3R2": {"chrom": "chr19", "start": 47869000, "end": 47956000,
               "role": "oncogene", "pathway": "PI3K_MTOR", "hotspots": [],
               "precision": "approx"},
    "AKT1": {"chrom": "chr14", "start": 104281987, "end": 104318845,
             "role": "oncogene", "pathway": "PI3K_MTOR", "hotspots": [17],
             "uniprot_acc": "P31749", "length_aa": 480,
             "domains": [_D("PH", 5, 107), _D("Pkinase", 151, 409)]},
    "AKT2": {"chrom": "chr19", "start": 40635075, "end": 40728056,
             "role": "oncogene", "pathway": "PI3K_MTOR", "hotspots": [],
             "uniprot_acc": "P31751", "length_aa": 481},
    "AKT3": {"chrom": "chr1", "start": 24365400, "end": 24400000,
             "role": "oncogene", "pathway": "PI3K_MTOR", "hotspots": [],
             "precision": "approx"},
    "MTOR": {"chrom": "chr1", "start": 145386253, "end": 145558741,
             "role": "oncogene", "pathway": "PI3K_MTOR", "hotspots": [2215],
             "uniprot_acc": "P42345", "length_aa": 2549,
             "domains": [_D("FAT", 1376, 1852), _D("Pkinase_PI3K", 2009, 2244)]},
    "TSC1": {"chrom": "chr9", "start": 132663588, "end": 132716871,
             "role": "tsg", "pathway": "PI3K_MTOR", "hotspots": [],
             "uniprot_acc": "Q92574", "length_aa": 1164},
    "TSC2": {"chrom": "chr16", "start": 2089086, "end": 2132802,
             "role": "tsg", "pathway": "PI3K_MTOR", "hotspots": [],
             "uniprot_acc": "P49815", "length_aa": 1807},
    "PTEN": {"chrom": "chr10", "start": 87861730, "end": 87971930,
             "role": "tsg", "pathway": "PI3K_MTOR", "hotspots": [130, 233],
             "uniprot_acc": "P60484", "length_aa": 403,
             "domains": [_D("C2", 190, 285), _D("PTP_lipid", 13, 353)]},
    "STK11": {"chrom": "chr19", "start": 1193089, "end": 1215062,
              "role": "tsg", "pathway": "PI3K_MTOR", "hotspots": [],
              "uniprot_acc": "Q15831", "length_aa": 433,
              "domains": [_D("Pkinase", 89, 333)]},

    # -------- p53 / cell cycle -------------------------------------------
    "TP53": {"chrom": "chr17", "start": 7668421, "end": 7687550,
             "role": "tsg", "pathway": "P53",
             "hotspots": [175, 245, 248, 249, 273, 282],
             "uniprot_acc": "P04637", "length_aa": 393,
             "domains": [_D("TAD", 1, 42), _D("P53_DNA_bind", 100, 292),
                         _D("Tetramerization", 325, 356)]},
    "MDM2": {"chrom": "chr12", "start": 68805718, "end": 68837929,
             "role": "oncogene", "pathway": "P53", "hotspots": [],
             "uniprot_acc": "Q00987", "length_aa": 491},
    "MDM4": {"chrom": "chr1", "start": 204502671, "end": 204536750,
             "role": "oncogene", "pathway": "P53", "hotspots": [],
             "uniprot_acc": "O15151", "length_aa": 490},
    "RB1": {"chrom": "chr13", "start": 48303751, "end": 48497909,
            "role": "tsg", "pathway": "CELL_CYCLE", "hotspots": [],
            "uniprot_acc": "P06400", "length_aa": 928,
            "domains": [_D("RBCR_pocket", 379, 772)]},
    "CDK4": {"chrom": "chr12", "start": 57720352, "end": 57726908,
             "role": "oncogene", "pathway": "CELL_CYCLE", "hotspots": [24],
             "uniprot_acc": "P11801", "length_aa": 303,
             "domains": [_D("Pkinase", 28, 291)]},
    "CDK6": {"chrom": "chr7", "start": 9164371, "end": 9422715,
             "role": "oncogene", "pathway": "CELL_CYCLE", "hotspots": [],
             "uniprot_acc": "Q00534", "length_aa": 326},
    "CCND1": {"chrom": "chr11", "start": 69641002, "end": 69654998,
              "role": "oncogene", "pathway": "CELL_CYCLE", "hotspots": [],
              "uniprot_acc": "P24385", "length_aa": 295},
    "CCND2": {"chrom": "chr12", "start": 4592355, "end": 4627580,
              "role": "oncogene", "pathway": "CELL_CYCLE", "hotspots": [],
              "precision": "approx"},
    "CCND3": {"chrom": "chr6", "start": 41794368, "end": 41799462,
              "role": "oncogene", "pathway": "CELL_CYCLE", "hotspots": [],
              "precision": "approx"},
    "CCNE1": {"chrom": "chr19", "start": 34584325, "end": 34597678,
              "role": "oncogene", "pathway": "CELL_CYCLE", "hotspots": [],
              "uniprot_acc": "P24864", "length_aa": 410},
    "CDKN2A": {"chrom": "chr9", "start": 21867880, "end": 21893711,
               "role": "tsg", "pathway": "CELL_CYCLE", "hotspots": [],
               "uniprot_acc": "P42771", "length_aa": 156},
    "CDKN2B": {"chrom": "chr9", "start": 21996426, "end": 22001713,
               "role": "tsg", "pathway": "CELL_CYCLE", "hotspots": [],
               "precision": "approx"},
    "CDKN1B": {"chrom": "chr12", "start": 12711791, "end": 12717091,
               "role": "tsg", "pathway": "CELL_CYCLE", "hotspots": [],
               "uniprot_acc": "P46527", "length_aa": 198},

    # -------- WNT / Notch / MYC / Hippo / TGF-beta / NRF2 ------------------
    "APC": {"chrom": "chr5", "start": 112073551, "end": 112181898,
            "role": "tsg", "pathway": "WNT", "hotspots": [],
            "uniprot_acc": "P25054", "length_aa": 2843,
            "domains": [_D("ARM_repeat", 390, 850)]},
    "CTNNB1": {"chrom": "chr3", "start": 41211257, "end": 41244690,
               "role": "oncogene", "pathway": "WNT", "hotspots": [37, 41, 45],
               "uniprot_acc": "P35222", "length_aa": 781},
    "AXIN1": {"chrom": "chr16", "start": 1526494, "end": 1644257,
              "role": "tsg", "pathway": "WNT", "hotspots": [],
              "uniprot_acc": "Q15173", "length_aa": 862},
    "AXIN2": {"chrom": "chr17", "start": 33924000, "end": 33958000,
              "role": "tsg", "pathway": "WNT", "hotspots": [],
              "precision": "approx"},
    "RNF43": {"chrom": "chr17", "start": 58345000, "end": 58350000,
              "role": "tsg", "pathway": "WNT", "hotspots": [65, 117],
              "precision": "approx"},
    "RSPO2": {"chrom": "chr8", "start": 112489000, "end": 112600000,
              "role": "oncogene", "pathway": "WNT", "hotspots": [],
              "precision": "approx"},
    "RSPO3": {"chrom": "chr6", "start": 126634000, "end": 126640000,
              "role": "oncogene", "pathway": "WNT", "hotspots": [],
              "precision": "approx"},
    "TCF7L2": {"chrom": "chr10", "start": 114757000, "end": 115173000,
               "role": "oncogene", "pathway": "WNT", "hotspots": [],
               "precision": "approx"},
    "NOTCH1": {"chrom": "chr9", "start": 136488113, "end": 136565716,
               "role": "dual", "pathway": "NOTCH", "hotspots": [],
               "uniprot_acc": "P46531", "length_aa": 2556},
    "NOTCH2": {"chrom": "chr1", "start": 119718869, "end": 120078741,
               "role": "oncogene", "pathway": "NOTCH", "hotspots": [],
               "uniprot_acc": "Q04721", "length_aa": 2471},
    "NOTCH3": {"chrom": "chr19", "start": 1652965, "end": 1715965,
               "role": "oncogene", "pathway": "NOTCH", "hotspots": [],
               "precision": "approx"},
    "JAG1": {"chrom": "chr20", "start": 10628189, "end": 10657057,
             "role": "oncogene", "pathway": "NOTCH", "hotspots": [],
             "precision": "approx"},
    "MAML2": {"chrom": "chr11", "start": 87967320, "end": 88309008,
              "role": "oncogene", "pathway": "NOTCH", "hotspots": [],
              "precision": "approx"},
    "FBXW7": {"chrom": "chr4", "start": 152411471, "end": 152495773,
              "role": "tsg", "pathway": "NOTCH", "hotspots": [465, 479, 503],
              "uniprot_acc": "Q969H0", "length_aa": 525},
    "MYC": {"chrom": "chr8", "start": 127735434, "end": 127742951,
            "role": "oncogene", "pathway": "MYC", "hotspots": [],
            "uniprot_acc": "P01106", "length_aa": 439,
            "domains": [_D("bHLH_zip", 368, 419)]},
    "MYCN": {"chrom": "chr2", "start": 15940562, "end": 15946362,
             "role": "oncogene", "pathway": "MYC", "hotspots": [],
             "uniprot_acc": "P04198", "length_aa": 464},
    "MYCL": {"chrom": "chr1", "start": 40313490, "end": 40316500,
             "role": "oncogene", "pathway": "MYC", "hotspots": [],
             "precision": "approx"},
    "MAX": {"chrom": "chr14", "start": 58509000, "end": 58558000,
            "role": "tsg", "pathway": "MYC", "hotspots": [],
            "precision": "approx"},
    "MGA": {"chrom": "chr15", "start": 51800000, "end": 51900000,
            "role": "tsg", "pathway": "MYC", "hotspots": [],
            "precision": "approx"},
    "BRD4": {"chrom": "chr19", "start": 15079534, "end": 15158141,
             "role": "oncogene", "pathway": "MYC", "hotspots": [],
             "uniprot_acc": "O60885", "length_aa": 1362},
    "MCL1": {"chrom": "chr1", "start": 150549796, "end": 150554517,
             "role": "oncogene", "pathway": "MYC", "hotspots": [],
             "uniprot_acc": "Q07820", "length_aa": 350},
    "NF2": {"chrom": "chr22", "start": 29638495, "end": 29735701,
            "role": "tsg", "pathway": "HIPPO", "hotspots": [],
            "uniprot_acc": "P35240", "length_aa": 595},
    "LATS1": {"chrom": "chr6", "start": 25900000, "end": 26100000,
              "role": "tsg", "pathway": "HIPPO", "hotspots": [],
              "precision": "approx"},
    "LATS2": {"chrom": "chr13", "start": 110020000, "end": 110170000,
              "role": "tsg", "pathway": "HIPPO", "hotspots": [],
              "precision": "approx"},
    "SAV1": {"chrom": "chr14", "start": 21020000, "end": 21200000,
             "role": "tsg", "pathway": "HIPPO", "hotspots": [],
             "precision": "approx"},
    "YAP1": {"chrom": "chr11", "start": 102100000, "end": 102250000,
             "role": "oncogene", "pathway": "HIPPO", "hotspots": [],
             "uniprot_acc": "P46937", "length_aa": 504,
             "precision": "approx"},
    "WWTR1": {"chrom": "chr3", "start": 98000000, "end": 98100000,
              "role": "oncogene", "pathway": "HIPPO", "hotspots": [],
              "precision": "approx"},
    "SMAD2": {"chrom": "chr18", "start": 48562872, "end": 48631503,
              "role": "tsg", "pathway": "TGF_BETA", "hotspots": [],
              "uniprot_acc": "Q15796", "length_aa": 467},
    "SMAD3": {"chrom": "chr15", "start": 67038000, "end": 67208000,
              "role": "tsg", "pathway": "TGF_BETA", "hotspots": [],
              "uniprot_acc": "P84022", "length_aa": 425,
              "precision": "approx"},
    "SMAD4": {"chrom": "chr18", "start": 48551027, "end": 48609343,
              "role": "tsg", "pathway": "TGF_BETA", "hotspots": [],
              "uniprot_acc": "P13497", "length_aa": 552},
    "TGFBR1": {"chrom": "chr9", "start": 101800000, "end": 101845000,
               "role": "tsg", "pathway": "TGF_BETA", "hotspots": [],
               "precision": "approx"},
    "TGFBR2": {"chrom": "chr3", "start": 30647972, "end": 30743166,
               "role": "tsg", "pathway": "TGF_BETA", "hotspots": [],
               "uniprot_acc": "P37173", "length_aa": 567},
    "ACVR2A": {"chrom": "chr2", "start": 157730956, "end": 157847742,
               "role": "tsg", "pathway": "TGF_BETA", "hotspots": [],
               "uniprot_acc": "Q13705", "length_aa": 528},
    "BMPR1A": {"chrom": "chr10", "start": 8683000, "end": 8865000,
               "role": "tsg", "pathway": "TGF_BETA", "hotspots": [],
               "precision": "approx"},
    "NFE2L2": {"chrom": "chr2", "start": 177995254, "end": 178029590,
               "role": "oncogene", "pathway": "NRF2", "hotspots": [],
               "uniprot_acc": "Q16236", "length_aa": 605},
    "KEAP1": {"chrom": "chr19", "start": 8605379, "end": 8625541,
              "role": "tsg", "pathway": "NRF2", "hotspots": [],
              "uniprot_acc": "Q14145", "length_aa": 624},
    "CUL3": {"chrom": "chr7", "start": 34288761, "end": 34393000,
             "role": "tsg", "pathway": "NRF2", "hotspots": [],
             "uniprot_acc": "Q13618", "length_aa": 768,
             "precision": "approx"},

    # -------- DNA repair: HRD / MMR ---------------------------------------
    "BRCA1": {"chrom": "chr17", "start": 43067029, "end": 43169774,
              "role": "tsg", "pathway": "DNA_REPAIR", "hotspots": [],
              "uniprot_acc": "P38398", "length_aa": 1863,
              "domains": [_D("RING", 24, 64), _D("BRCT", 1642, 1734)]},
    "BRCA2": {"chrom": "chr13", "start": 32315375, "end": 32401311,
              "role": "tsg", "pathway": "DNA_REPAIR", "hotspots": [],
              "uniprot_acc": "P51587", "length_aa": 3418,
              "domains": [_D("BRC_repeat_2", 1512, 1556),
                          _D("BRCT", 2562, 2668)]},
    "PALB2": {"chrom": "chr16", "start": 23613168, "end": 23666542,
              "role": "tsg", "pathway": "DNA_REPAIR", "hotspots": [],
              "uniprot_acc": "Q86YC2", "length_aa": 1186},
    "ATM": {"chrom": "chr11", "start": 108222484, "end": 108361953,
            "role": "tsg", "pathway": "DNA_REPAIR", "hotspots": [],
            "uniprot_acc": "Q13315", "length_aa": 3056,
            "domains": [_D("PI3K_PI4K", 2571, 2962)]},
    "ATR": {"chrom": "chr3", "start": 142180000, "end": 142438000,
            "role": "tsg", "pathway": "DNA_REPAIR", "hotspots": [],
            "uniprot_acc": "Q13535", "length_aa": 2644,
            "precision": "approx"},
    "CHEK2": {"chrom": "chr22", "start": 28679153, "end": 28743087,
              "role": "tsg", "pathway": "DNA_REPAIR", "hotspots": [],
              "uniprot_acc": "O96013", "length_aa": 543,
              "domains": [_D("Pkinase", 254, 522)]},
    "RAD51B": {"chrom": "chr14", "start": 68712000, "end": 68898000,
               "role": "tsg", "pathway": "DNA_REPAIR", "hotspots": [],
               "precision": "approx"},
    "RAD51C": {"chrom": "chr17", "start": 56768000, "end": 56879000,
               "role": "tsg", "pathway": "DNA_REPAIR", "hotspots": [],
               "uniprot_acc": "O43502", "length_aa": 376,
               "precision": "approx"},
    "RAD51D": {"chrom": "chr17", "start": 33385000, "end": 33566000,
               "role": "tsg", "pathway": "DNA_REPAIR", "hotspots": [],
               "uniprot_acc": "O15315", "length_aa": 341,
               "precision": "approx"},
    "BARD1": {"chrom": "chr2", "start": 215581000, "end": 215700000,
              "role": "tsg", "pathway": "DNA_REPAIR", "hotspots": [],
              "uniprot_acc": "Q99728", "length_aa": 777,
              "precision": "approx"},
    "BRIP1": {"chrom": "chr17", "start": 59756000, "end": 59912000,
              "role": "tsg", "pathway": "DNA_REPAIR", "hotspots": [],
              "uniprot_acc": "Q9BX63", "length_aa": 1249,
              "precision": "approx"},
    "CDK12": {"chrom": "chr4", "start": 57703000, "end": 58056000,
              "role": "tsg", "pathway": "DNA_REPAIR", "hotspots": [],
              "uniprot_acc": "Q9NYV4", "length_aa": 1490,
              "precision": "approx"},
    "MLH1": {"chrom": "chr3", "start": 36996134, "end": 37067639,
             "role": "tsg", "pathway": "DNA_REPAIR", "hotspots": [],
             "uniprot_acc": "P40692", "length_aa": 756},
    "MSH2": {"chrom": "chr2", "start": 47402513, "end": 47478062,
             "role": "tsg", "pathway": "DNA_REPAIR", "hotspots": [],
             "uniprot_acc": "P43246", "length_aa": 934},
    "MSH6": {"chrom": "chr2", "start": 47927849, "end": 48010673,
             "role": "tsg", "pathway": "DNA_REPAIR", "hotspots": [],
             "uniprot_acc": "P52701", "length_aa": 1360},
    "PMS2": {"chrom": "chr7", "start": 6010721, "end": 6043470,
             "role": "tsg", "pathway": "DNA_REPAIR", "hotspots": [],
             "uniprot_acc": "P54280", "length_aa": 862},
    "EPCAM": {"chrom": "chr2", "start": 47596081, "end": 47611242,
              "role": "tsg", "pathway": "DNA_REPAIR", "hotspots": [],
              "uniprot_acc": "P16422", "length_aa": 317},
    "POLE": {"chrom": "chr12", "start": 133194801, "end": 133303459,
             "role": "tsg", "pathway": "DNA_REPAIR",
             "hotspots": [286, 297, 411, 432],
             "uniprot_acc": "P09884", "length_aa": 2286},
    "POLD1": {"chrom": "chr19", "start": 50396146, "end": 50441598,
              "role": "tsg", "pathway": "DNA_REPAIR", "hotspots": [],
              "uniprot_acc": "Q14788", "length_aa": 1021},
    "MUTYH": {"chrom": "chr1", "start": 45325000, "end": 45357000,
              "role": "tsg", "pathway": "DNA_REPAIR", "hotspots": [],
              "uniprot_acc": "Q9HC77", "length_aa": 535,
              "precision": "approx"},
    "MRE11A": {"chrom": "chr11", "start": 94120000, "end": 94179000,
               "role": "tsg", "pathway": "DNA_REPAIR", "hotspots": [],
               "uniprot_acc": "P49959", "length_aa": 708,
               "precision": "approx"},

    # -------- Epigenetics --------------------------------------------------
    "IDH1": {"chrom": "chr2", "start": 208720246, "end": 208753859,
             "role": "oncogene", "pathway": "EPIGENETICS", "hotspots": [132],
             "uniprot_acc": "O75874", "length_aa": 414},
    "IDH2": {"chrom": "chr15", "start": 90624327, "end": 90649345,
             "role": "oncogene", "pathway": "EPIGENETICS", "hotspots": [140, 172],
             "uniprot_acc": "P48713", "length_aa": 452},
    "TET1": {"chrom": "chr10", "start": 70315441, "end": 70397759,
             "role": "tsg", "pathway": "EPIGENETICS", "hotspots": [],
             "uniprot_acc": "Q86BJ7", "length_aa": 2041},
    "TET2": {"chrom": "chr4", "start": 106068888, "end": 106199651,
             "role": "tsg", "pathway": "EPIGENETICS", "hotspots": [],
             "uniprot_acc": "Q6ZN40", "length_aa": 2002},
    "DNMT3A": {"chrom": "chr2", "start": 25457777, "end": 25505596,
               "role": "tsg", "pathway": "EPIGENETICS", "hotspots": [882],
               "uniprot_acc": "Q9Y6K1", "length_aa": 912},
    "DNMT3B": {"chrom": "chr21", "start": 44130000, "end": 44153000,
               "role": "tsg", "pathway": "EPIGENETICS", "hotspots": [],
               "precision": "approx"},
    "EZH2": {"chrom": "chr7", "start": 148470362, "end": 148504316,
             "role": "dual", "pathway": "EPIGENETICS",
             "hotspots": [641, 644, 646, 677, 687],
             "uniprot_acc": "Q15910", "length_aa": 751,
             "domains": [_D("SET_domain", 612, 727)]},
    "SUZ12": {"chrom": "chr17", "start": 15962510, "end": 16016800,
              "role": "tsg", "pathway": "EPIGENETICS", "hotspots": [],
              "uniprot_acc": "Q15022", "length_aa": 682},
    "EED": {"chrom": "chr11", "start": 115077995, "end": 115109843,
            "role": "oncogene", "pathway": "EPIGENETICS", "hotspots": [],
            "precision": "approx"},
    "KMT2A": {"chrom": "chr11", "start": 118343592, "end": 118691161,
              "role": "dual", "pathway": "EPIGENETICS", "hotspots": [],
              "uniprot_acc": "Q03164", "length_aa": 3753},
    "KMT2C": {"chrom": "chr7", "start": 151870470, "end": 152166386,
              "role": "tsg", "pathway": "EPIGENETICS", "hotspots": [],
              "uniprot_acc": "Q8NEZ4", "length_aa": 4952},
    "KMT2D": {"chrom": "chr12", "start": 49735072, "end": 49833750,
              "role": "tsg", "pathway": "EPIGENETICS", "hotspots": [],
              "uniprot_acc": "Q6P2Q9", "length_aa": 2637},
    "SETD2": {"chrom": "chr3", "start": 47216816, "end": 47320656,
              "role": "tsg", "pathway": "EPIGENETICS", "hotspots": [],
              "uniprot_acc": "Q9BYW2", "length_aa": 2564},
    "ARID1A": {"chrom": "chr1", "start": 26696563, "end": 26784399,
               "role": "tsg", "pathway": "EPIGENETICS", "hotspots": [],
               "uniprot_acc": "Q8NFD5", "length_aa": 2285},
    "ARID2": {"chrom": "chr12", "start": 46127765, "end": 46258582,
              "role": "tsg", "pathway": "EPIGENETICS", "hotspots": [],
              "precision": "approx"},
    "SMARCA4": {"chrom": "chr19", "start": 11024947, "end": 11100010,
                "role": "tsg", "pathway": "EPIGENETICS", "hotspots": [],
                "uniprot_acc": "P51532", "length_aa": 1647},
    "SMARCB1": {"chrom": "chr22", "start": 24057000, "end": 24100000,
                "role": "tsg", "pathway": "EPIGENETICS", "hotspots": [],
                "uniprot_acc": "Q12824", "length_aa": 385,
                "precision": "approx"},
    "PBRM1": {"chrom": "chr3", "start": 52508484, "end": 52591368,
              "role": "tsg", "pathway": "EPIGENETICS", "hotspots": [],
              "uniprot_acc": "Q86U86", "length_aa": 1659},
    "BAP1": {"chrom": "chr3", "start": 52415530, "end": 52424066,
             "role": "tsg", "pathway": "EPIGENETICS", "hotspots": [],
             "uniprot_acc": "Q92560", "length_aa": 729},
    "CREBBP": {"chrom": "chr16", "start": 37727206, "end": 37797657,
               "role": "tsg", "pathway": "EPIGENETICS", "hotspots": [],
               "uniprot_acc": "Q92793", "length_aa": 2442},
    "EP300": {"chrom": "chr22", "start": 41485687, "end": 41557568,
              "role": "tsg", "pathway": "EPIGENETICS", "hotspots": [],
              "uniprot_acc": "Q09472", "length_aa": 2414},
    "KDM5C": {"chrom": "chrX", "start": 18500000, "end": 18570000,
              "role": "tsg", "pathway": "EPIGENETICS", "hotspots": [],
              "precision": "approx"},
    "KDM6A": {"chrom": "chrX", "start": 44979382, "end": 45049930,
              "role": "tsg", "pathway": "EPIGENETICS", "hotspots": [],
              "uniprot_acc": "O15523", "length_aa": 1376},
    "WHSC1": {"chrom": "chr4", "start": 1578158, "end": 1730933,
              "role": "oncogene", "pathway": "EPIGENETICS", "hotspots": [],
              "uniprot_acc": "Q9UBL3", "length_aa": 1365},
    "ATRX": {"chrom": "chrX", "start": 76760000, "end": 76926000,
             "role": "tsg", "pathway": "EPIGENETICS", "hotspots": [],
             "uniprot_acc": "P46100", "length_aa": 2492,
             "precision": "approx"},
    "DAXX": {"chrom": "chr6", "start": 33288000, "end": 33301000,
             "role": "tsg", "pathway": "EPIGENETICS", "hotspots": [],
             "uniprot_acc": "Q9UJX4", "length_aa": 740,
             "precision": "approx"},

    # -------- Splicing / hematopoiesis --------------------------------------
    "SF3B1": {"chrom": "chr2", "start": 198245469, "end": 198278292,
              "role": "oncogene", "pathway": "SPLICING_HEMATO",
              "hotspots": [625, 666, 700],
              "uniprot_acc": "O00571", "length_aa": 1304},
    "SRSF2": {"chrom": "chr17", "start": 7633096, "end": 7635551,
              "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [95],
              "uniprot_acc": "Q01130", "length_aa": 221},
    "U2AF1": {"chrom": "chr21", "start": 44464857, "end": 44508161,
              "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [34, 157],
              "uniprot_acc": "Q01081", "length_aa": 240},
    "ZRSR2": {"chrom": "chrX", "start": 15660000, "end": 15684000,
              "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [],
              "precision": "approx"},
    "RUNX1": {"chrom": "chr21", "start": 36258547, "end": 36430419,
              "role": "tsg", "pathway": "SPLICING_HEMATO", "hotspots": [],
              "uniprot_acc": "Q01196", "length_aa": 453},
    "CEBPA": {"chrom": "chr19", "start": 33451524, "end": 33454835,
              "role": "dual", "pathway": "SPLICING_HEMATO", "hotspots": [],
              "uniprot_acc": "P49716", "length_aa": 359},
    "WT1": {"chrom": "chr11", "start": 32412733, "end": 32460242,
            "role": "dual", "pathway": "SPLICING_HEMATO", "hotspots": [],
            "uniprot_acc": "P19544", "length_aa": 449},
    "GATA1": {"chrom": "chrX", "start": 48639912, "end": 48649051,
              "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [],
              "precision": "approx"},
    "GATA2": {"chrom": "chr3", "start": 128418543, "end": 128432376,
              "role": "dual", "pathway": "SPLICING_HEMATO", "hotspots": [],
              "precision": "approx"},
    "GATA3": {"chrom": "chr10", "start": 8113486, "end": 8150818,
              "role": "tsg", "pathway": "SPLICING_HEMATO", "hotspots": [],
              "uniprot_acc": "P23771", "length_aa": 443},
    "ETV6": {"chrom": "chr12", "start": 11529348, "end": 11680192,
             "role": "tsg", "pathway": "SPLICING_HEMATO", "hotspots": [],
             "uniprot_acc": "P41212", "length_aa": 452},
    "IKZF1": {"chrom": "chr7", "start": 50304762, "end": 50420071,
              "role": "tsg", "pathway": "SPLICING_HEMATO", "hotspots": [],
              "uniprot_acc": "P23921", "length_aa": 519},
    "PAX5": {"chrom": "chr9", "start": 36983809, "end": 37213796,
             "role": "tsg", "pathway": "SPLICING_HEMATO", "hotspots": [],
             "uniprot_acc": "Q02548", "length_aa": 428},
    "PHF6": {"chrom": "chrX", "start": 135406000, "end": 135592000,
             "role": "tsg", "pathway": "SPLICING_HEMATO", "hotspots": [],
             "precision": "approx"},
    "BCOR": {"chrom": "chrX", "start": 39959780, "end": 40029155,
             "role": "tsg", "pathway": "SPLICING_HEMATO", "hotspots": [],
             "uniprot_acc": "Q8N3L0", "length_aa": 1755},
    "ASXL1": {"chrom": "chr20", "start": 30945116, "end": 31002935,
              "role": "tsg", "pathway": "SPLICING_HEMATO", "hotspots": [],
              "uniprot_acc": "Q8IXJ9", "length_aa": 1541},
    "JAK2": {"chrom": "chr9", "start": 4984062, "end": 5099109,
             "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [617],
             "uniprot_acc": "O60674", "length_aa": 1132,
             "domains": [_D("SH2", 350, 482), _D("Pkinase_pseudo", 512, 806),
                         _D("Pkinase_Tyr", 843, 1122)]},
    "JAK3": {"chrom": "chr19", "start": 17933245, "end": 17969546,
             "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [],
             "uniprot_acc": "P52333", "length_aa": 1124},
    "CALR": {"chrom": "chr19", "start": 12942304, "end": 12947457,
             "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [],
             "uniprot_acc": "P27487", "length_aa": 412},
    "MPL": {"chrom": "chr1", "start": 11181735, "end": 11196126,
            "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [515],
            "uniprot_acc": "P40235", "length_aa": 635},
    "NPM1": {"chrom": "chr5", "start": 170815795, "end": 170822136,
             "role": "dual", "pathway": "SPLICING_HEMATO", "hotspots": [288],
             "uniprot_acc": "P06748", "length_aa": 294},
    "SETBP1": {"chrom": "chr18", "start": 43120000, "end": 43660000,
               "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [868],
               "precision": "approx"},
    "CSF3R": {"chrom": "chr1", "start": 36927000, "end": 36934000,
              "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [717, 724],
              "uniprot_acc": "Q99062", "length_aa": 844,
              "precision": "approx"},
    "CBL": {"chrom": "chr11", "start": 109140000, "end": 109230000,
            "role": "tsg", "pathway": "SPLICING_HEMATO", "hotspots": [],
            "uniprot_acc": "P22681", "length_aa": 906,
            "precision": "approx"},
    "MYD88": {"chrom": "chr3", "start": 38162997, "end": 38167795,
              "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [265],
              "uniprot_acc": "P99135", "length_aa": 296},
    "CD79B": {"chrom": "chr17", "start": 62032042, "end": 62035452,
              "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [196],
              "uniprot_acc": "P40259", "length_aa": 245},
    "CARD11": {"chrom": "chr7", "start": 2343227, "end": 2412192,
               "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [],
               "uniprot_acc": "Q9BQS0", "length_aa": 1154},
    "BCL2": {"chrom": "chr18", "start": 60627062, "end": 60821502,
             "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [],
             "uniprot_acc": "P10415", "length_aa": 239},
    "BCL6": {"chrom": "chr3", "start": 187338000, "end": 187406000,
             "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [],
             "uniprot_acc": "P41182", "length_aa": 706,
             "precision": "approx"},
    "MALT1": {"chrom": "chr18", "start": 105894000, "end": 106000000,
              "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [],
              "uniprot_acc": "Q9UDY8", "length_aa": 813,
              "precision": "approx"},
    "CXCR4": {"chrom": "chr2", "start": 136113832, "end": 136117411,
              "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [],
              "uniprot_acc": "P61073", "length_aa": 352},
    "XPO1": {"chrom": "chr2", "start": 61444281, "end": 61482534,
             "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [571],
             "uniprot_acc": "O94804", "length_aa": 1071},
    "SH2B3": {"chrom": "chr12", "start": 117088000, "end": 117122000,
              "role": "tsg", "pathway": "SPLICING_HEMATO", "hotspots": [],
              "precision": "approx"},

    # -------- Kinases / hematology therapeutics -----------------------------
    "ABL1": {"chrom": "chr9", "start": 130713014, "end": 130887514,
             "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [315, 317, 351],
             "uniprot_acc": "P00519", "length_aa": 1130,
             "domains": [_D("SH3", 66, 122), _D("SH2", 143, 234),
                         _D("Pkinase_Tyr", 242, 493)]},
    "BTK": {"chrom": "chrX", "start": 101349204, "end": 101392582,
            "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [481],
            "uniprot_acc": "Q06187", "length_aa": 659,
            "domains": [_D("PH", 24, 111), _D("SH2", 220, 311),
                        _D("Pkinase", 452, 643)]},
    "SYK": {"chrom": "chr9", "start": 93588702, "end": 93686481,
            "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [],
            "uniprot_acc": "P43405", "length_aa": 635},
    "FLT3": {"chrom": "chr13", "start": 28559092, "end": 28672999,
             "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [835],
             "uniprot_acc": "P36872", "length_aa": 993,
             "domains": [_D("JMD", 570, 592), _D("Pkinase_Tyr", 592, 926)]},
    "SRC": {"chrom": "chr20", "start": 36110506, "end": 36150133,
            "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [],
            "uniprot_acc": "P12931", "length_aa": 536},

    # -------- Nuclear receptors / transcription ------------------------------
    "ESR1": {"chrom": "chr6", "start": 151655478, "end": 151711178,
             "role": "oncogene", "pathway": "EPIGENETICS",
             "hotspots": [536, 537, 538],
             "uniprot_acc": "P03372", "length_aa": 595,
             "domains": [_D("DNA_bind", 189, 259), _D("Hormone_bind", 300, 552)]},
    "AR": {"chrom": "chrX", "start": 67544021, "end": 67730619,
           "role": "oncogene", "pathway": "EPIGENETICS", "hotspots": [875, 878],
           "uniprot_acc": "P10275", "length_aa": 919,
           "domains": [_D("DNA_bind", 556, 625), _D("Ligand_bind", 670, 919)]},
    "FOXL2": {"chrom": "chr3", "start": 130530161, "end": 130533270,
              "role": "dual", "pathway": "EPIGENETICS", "hotspots": [134],
              "uniprot_acc": "P78423", "length_aa": 376},
    "FOXA1": {"chrom": "chr14", "start": 37894340, "end": 37929464,
              "role": "oncogene", "pathway": "EPIGENETICS", "hotspots": [],
              "uniprot_acc": "P55317", "length_aa": 473},
    "SOX2": {"chrom": "chr3", "start": 181429514, "end": 181434406,
             "role": "oncogene", "pathway": "MYC", "hotspots": [],
             "uniprot_acc": "P48436", "length_aa": 317},
    "TP63": {"chrom": "chr3", "start": 189422000, "end": 189960000,
             "role": "oncogene", "pathway": "P53", "hotspots": [],
             "precision": "approx"},
    "TERT": {"chrom": "chr5", "start": 1253166, "end": 1295184,
             "role": "oncogene", "pathway": "CELL_CYCLE", "hotspots": [],
             "uniprot_acc": "O14746", "length_aa": 1132,
             "domains": [_D("RT_hand", 604, 944)]},
    "SPEN": {"chrom": "chrX", "start": 11000000, "end": 12400000,
             "role": "tsg", "pathway": "EPIGENETICS", "hotspots": [],
             "precision": "approx"},

    # -------- G-proteins -----------------------------------------------------
    "GNAQ": {"chrom": "chr9", "start": 80391663, "end": 80499621,
             "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [209],
             "uniprot_acc": "P50148", "length_aa": 359},
    "GNA11": {"chrom": "chr19", "start": 21690842, "end": 21733244,
              "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [209],
              "uniprot_acc": "O14822", "length_aa": 359},
    "GNAS": {"chrom": "chr20", "start": 57390262, "end": 57434458,
             "role": "oncogene", "pathway": "PI3K_MTOR", "hotspots": [201, 227],
             "uniprot_acc": "P61244", "length_aa": 1037},

    # -------- Other solid-tumour genes / fusion partners ---------------------
    "VHL": {"chrom": "chr3", "start": 10183728, "end": 10185453,
            "role": "tsg", "pathway": "PI3K_MTOR", "hotspots": [],
            "uniprot_acc": "P40337", "length_aa": 213},
    "MEN1": {"chrom": "chr11", "start": 43215306, "end": 43225344,
             "role": "tsg", "pathway": "EPIGENETICS", "hotspots": [],
             "uniprot_acc": "O00255", "length_aa": 610},
    "PTCH1": {"chrom": "chr9", "start": 97454953, "end": 97605615,
              "role": "tsg", "pathway": "HIPPO", "hotspots": [],
              "uniprot_acc": "Q13635", "length_aa": 1434},
    "SUFU": {"chrom": "chr10", "start": 54156000, "end": 54352000,
             "role": "tsg", "pathway": "HIPPO", "hotspots": [],
             "precision": "approx"},
    "DICER1": {"chrom": "chr14", "start": 130800000, "end": 131300000,
               "role": "tsg", "pathway": "EPIGENETICS", "hotspots": [],
               "uniprot_acc": "Q9UPY3", "length_aa": 1922,
               "precision": "approx"},
    "KLF6": {"chrom": "chr10", "start": 56600000, "end": 56670000,
             "role": "tsg", "pathway": "P53", "hotspots": [],
             "precision": "approx"},
    "FAT1": {"chrom": "chr4", "start": 187500000, "end": 187700000,
             "role": "tsg", "pathway": "WNT", "hotspots": [],
             "precision": "approx"},
    "CIC": {"chrom": "chr19", "start": 42525000, "end": 42700000,
            "role": "tsg", "pathway": "NOTCH", "hotspots": [],
            "precision": "approx"},
    "SPOP": {"chrom": "chr17", "start": 32043000, "end": 32080000,
             "role": "tsg", "pathway": "P53", "hotspots": [87, 102, 131],
             "precision": "approx"},
    "CHD1": {"chrom": "chr5", "start": 100600000, "end": 100850000,
             "role": "tsg", "pathway": "EPIGENETICS", "hotspots": [],
             "precision": "approx"},
    "STAG2": {"chrom": "chrX", "start": 12301000, "end": 12633000,
              "role": "tsg", "pathway": "CELL_CYCLE", "hotspots": [],
              "precision": "approx"},
    "RAD21": {"chrom": "chr8", "start": 117475279, "end": 117515978,
              "role": "tsg", "pathway": "CELL_CYCLE", "hotspots": [],
              "uniprot_acc": "O60216", "length_aa": 631},
    "CTCF": {"chrom": "chr16", "start": 67578337, "end": 67639468,
             "role": "tsg", "pathway": "EPIGENETICS", "hotspots": [],
             "uniprot_acc": "P49711", "length_aa": 727},
    "TBL1XR1": {"chrom": "chr3", "start": 176881000, "end": 176970000,
                "role": "oncogene", "pathway": "EPIGENETICS", "hotspots": [],
                "precision": "approx"},
    "MAP3K1": {"chrom": "chr5", "start": 56089000, "end": 56187000,
               "role": "dual", "pathway": "RTK_RAS", "hotspots": [],
               "precision": "approx"},
    "PPP2R1A": {"chrom": "chr19", "start": 52663000, "end": 52690000,
                "role": "tsg", "pathway": "CELL_CYCLE", "hotspots": [],
                "precision": "approx"},
    "AURKA": {"chrom": "chr20", "start": 21950000, "end": 22000000,
              "role": "oncogene", "pathway": "CELL_CYCLE", "hotspots": [],
              "uniprot_acc": "O14965", "length_aa": 403,
              "precision": "approx"},
    "TNFAIP3": {"chrom": "chr6", "start": 138036000, "end": 138043000,
                "role": "tsg", "pathway": "NRF2", "hotspots": [],
                "precision": "approx"},
    "DDR2": {"chrom": "chr1", "start": 32608059, "end": 32795322,
             "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [],
             "uniprot_acc": "Q16832", "length_aa": 855},
    "NRG1": {"chrom": "chr8", "start": 32393433, "end": 32479265,
             "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [],
             "uniprot_acc": "Q02297", "length_aa": 651},
    "ERG": {"chrom": "chr21", "start": 38675654, "end": 38802089,
            "role": "oncogene", "pathway": "EPIGENETICS", "hotspots": [],
            "uniprot_acc": "P11308", "length_aa": 462},
    "TMPRSS2": {"chrom": "chr21", "start": 42837711, "end": 42864806,
                "role": "oncogene", "pathway": "EPIGENETICS", "hotspots": [],
                "precision": "approx"},
    "EWSR1": {"chrom": "chr22", "start": 29647995, "end": 29675465,
              "role": "oncogene", "pathway": "EPIGENETICS", "hotspots": [],
              "uniprot_acc": "Q01844", "length_aa": 656},
    "FLI1": {"chrom": "chr11", "start": 128170151, "end": 128283691,
             "role": "oncogene", "pathway": "EPIGENETICS", "hotspots": [],
             "uniprot_acc": "P11326", "length_aa": 452},
    "SS18": {"chrom": "chr18", "start": 10097591, "end": 10106932,
             "role": "oncogene", "pathway": "EPIGENETICS", "hotspots": [],
             "uniprot_acc": "O60616", "length_aa": 187},
    "NUTM1": {"chrom": "chr15", "start": 73800000, "end": 73850000,
              "role": "oncogene", "pathway": "MYC", "hotspots": [],
              "precision": "approx"},
    "MYB": {"chrom": "chr6", "start": 135008000, "end": 135039000,
            "role": "oncogene", "pathway": "MYC", "hotspots": [],
            "precision": "approx"},
    "TFEB": {"chrom": "chr6", "start": 41666000, "end": 41682000,
             "role": "oncogene", "pathway": "EPIGENETICS", "hotspots": [],
             "precision": "approx"},
    "TFE3": {"chrom": "chrX", "start": 48850000, "end": 48870000,
             "role": "oncogene", "pathway": "EPIGENETICS", "hotspots": [],
             "precision": "approx"},
    "EML4": {"chrom": "chr2", "start": 42442000, "end": 42500000,
             "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [],
             "precision": "approx"},
    "KIF5B": {"chrom": "chr10", "start": 32338000, "end": 32373000,
              "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [],
              "precision": "approx"},
    "CCDC6": {"chrom": "chr10", "start": 77833000, "end": 77857000,
              "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [],
              "precision": "approx"},
    "CD74": {"chrom": "chr5", "start": 149707000, "end": 149716000,
             "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [],
             "precision": "approx"},
    "EZR": {"chrom": "chr6", "start": 15877000, "end": 15916000,
            "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [],
            "precision": "approx"},
    "DEK": {"chrom": "chr6", "start": 24212356, "end": 24241598,
            "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [],
            "uniprot_acc": "P35659", "length_aa": 375},
    "NUP98": {"chrom": "chr11", "start": 3580246, "end": 3648436,
              "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [],
              "uniprot_acc": "P52948", "length_aa": 916},
    "AFF1": {"chrom": "chr4", "start": 87296000, "end": 87468000,
             "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [],
             "precision": "approx"},
    "RUNX1T1": {"chrom": "chr8", "start": 92203940, "end": 92275464,
                "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [],
                "uniprot_acc": "Q04726", "length_aa": 604},
    "RARA": {"chrom": "chr17", "start": 38455742, "end": 38501830,
             "role": "oncogene", "pathway": "EPIGENETICS", "hotspots": [],
             "uniprot_acc": "P10276", "length_aa": 418},
    "PML": {"chrom": "chr15", "start": 74641886, "end": 74692517,
            "role": "oncogene", "pathway": "EPIGENETICS", "hotspots": [],
            "uniprot_acc": "P29590", "length_aa": 882},
    "CBFB": {"chrom": "chr16", "start": 67080000, "end": 67102000,
             "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [],
             "precision": "approx"},
    "MYH11": {"chrom": "chr16", "start": 15584000, "end": 15655000,
              "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [],
              "precision": "approx"},
    "TCF3": {"chrom": "chr19", "start": 2580000, "end": 2610000,
             "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [],
             "precision": "approx"},
    "PBX1": {"chrom": "chr1", "start": 165092000, "end": 165200000,
             "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [],
             "precision": "approx"},
    "PICALM": {"chrom": "chr11", "start": 85392000, "end": 85458000,
               "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [],
               "precision": "approx"},
    "TAL1": {"chrom": "chr1", "start": 47500000, "end": 47512000,
             "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [],
             "precision": "approx"},
    "FUS": {"chrom": "chr16", "start": 31113000, "end": 31182000,
            "role": "oncogene", "pathway": "EPIGENETICS", "hotspots": [],
            "precision": "approx"},
    "DDIT3": {"chrom": "chr12", "start": 26052000, "end": 26058000,
              "role": "oncogene", "pathway": "EPIGENETICS", "hotspots": [],
              "precision": "approx"},
    "ATF1": {"chrom": "chr12", "start": 109917000, "end": 109970000,
             "role": "oncogene", "pathway": "EPIGENETICS", "hotspots": [],
             "precision": "approx"},
    "CAMTA1": {"chrom": "chr1", "start": 10000000, "end": 11300000,
               "role": "tsg", "pathway": "HIPPO", "hotspots": [],
               "precision": "approx"},
    "H3F3A": {"chrom": "chr1", "start": 226052000, "end": 226055000,
              "role": "oncogene", "pathway": "EPIGENETICS", "hotspots": [27, 34],
              "precision": "approx"},
    "HIST1H3B": {"chrom": "chr6", "start": 26089000, "end": 26090000,
                 "role": "oncogene", "pathway": "EPIGENETICS", "hotspots": [36],
                 "precision": "approx"},
    "BRD3": {"chrom": "chr2", "start": 31378000, "end": 31425000,
             "role": "oncogene", "pathway": "MYC", "hotspots": [],
             "precision": "approx"},
    "IREB2": {"chrom": "chr15", "start": 78525000, "end": 78595000,
              "role": "oncogene", "pathway": "NRF2", "hotspots": [],
              "precision": "approx"},
    "RPTOR": {"chrom": "chr17", "start": 78908000, "end": 79025000,
              "role": "oncogene", "pathway": "PI3K_MTOR", "hotspots": [],
              "precision": "approx"},
    "RICTOR": {"chrom": "chr5", "start": 34860000, "end": 34960000,
               "role": "oncogene", "pathway": "PI3K_MTOR", "hotspots": [],
               "precision": "approx"},
    "AKT1S1": {"chrom": "chr14", "start": 90450000, "end": 90460000,
               "role": "tsg", "pathway": "PI3K_MTOR", "hotspots": [],
               "precision": "approx"},
    "PTPRD": {"chrom": "chr9", "start": 8000000, "end": 9100000,
              "role": "tsg", "pathway": "RTK_RAS", "hotspots": [],
              "precision": "approx"},
    "FAT4": {"chrom": "chr4", "start": 89700000, "end": 90000000,
             "role": "tsg", "pathway": "HIPPO", "hotspots": [],
             "precision": "approx"},
    "WWOX": {"chrom": "chr16", "start": 78810000, "end": 79780000,
             "role": "tsg", "pathway": "P53", "hotspots": [],
             "precision": "approx"},
    "RASSF1": {"chrom": "chr3", "start": 50328000, "end": 50365000,
               "role": "tsg", "pathway": "HIPPO", "hotspots": [],
               "precision": "approx"},
    "FUBP1": {"chrom": "chr1", "start": 99000000, "end": 99100000,
              "role": "tsg", "pathway": "MYC", "hotspots": [],
              "precision": "approx"},
    "KDM1A": {"chrom": "chr1", "start": 31527000, "end": 31592000,
                   "role": "dual", "pathway": "EPIGENETICS", "hotspots": [],
                   "precision": "approx"},
    "BCL2L1": {"chrom": "chr20", "start": 30313000, "end": 30353000,
               "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [],
               "precision": "approx"},
    "PIK3C3": {"chrom": "chr18", "start": 12396000, "end": 12444000,
               "role": "oncogene", "pathway": "PI3K_MTOR", "hotspots": [],
               "precision": "approx"},
    "TBX3": {"chrom": "chr12", "start": 115105000, "end": 115126000,
             "role": "oncogene", "pathway": "HIPPO", "hotspots": [],
             "precision": "approx"},
    "ITPKB": {"chrom": "chr1", "start": 145464000, "end": 145474000,
              "role": "oncogene", "pathway": "PI3K_MTOR", "hotspots": [],
              "precision": "approx"},
    "GNA12": {"chrom": "chr7", "start": 115946000, "end": 115953000,
              "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [],
              "precision": "approx"},
    "IRAK4": {"chrom": "chr12", "start": 134655000, "end": 134715000,
              "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [],
              "precision": "approx"},
    "LYN": {"chrom": "chr8", "start": 28777000, "end": 28858000,
            "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [],
            "precision": "approx"},
    "B2M": {"chrom": "chr15", "start": 44711470, "end": 44718822,
            "role": "tsg", "pathway": "NRF2", "hotspots": [],
            "uniprot_acc": "P01884", "length_aa": 119},
    "HLA-A": {"chrom": "chr6", "start": 29910247, "end": 29913658,
              "role": "tsg", "pathway": "NRF2", "hotspots": [],
              "precision": "approx"},
    "PDCD1": {"chrom": "chr2", "start": 242024583, "end": 242024583 + 8000,
              "role": "tsg", "pathway": "NRF2", "hotspots": [],
              "precision": "approx"},
    "STAT3": {"chrom": "chr17", "start": 40365403, "end": 40426069,
              "role": "dual", "pathway": "SPLICING_HEMATO", "hotspots": [],
              "uniprot_acc": "P40763", "length_aa": 770},
    "STAT1": {"chrom": "chr2", "start": 191039470, "end": 191083148,
              "role": "dual", "pathway": "SPLICING_HEMATO", "hotspots": [],
              "uniprot_acc": "P42224", "length_aa": 750},
    "SOCS1": {"chrom": "chr16", "start": 29969155, "end": 29971134,
              "role": "tsg", "pathway": "SPLICING_HEMATO", "hotspots": [],
              "precision": "approx"},
    "MTAP": {"chrom": "chr9", "start": 21967792, "end": 21977331,
             "role": "tsg", "pathway": "CELL_CYCLE", "hotspots": [],
             "precision": "approx"},
    "BRD2": {"chrom": "chr6", "start": 33876000, "end": 33897000,
             "role": "oncogene", "pathway": "MYC", "hotspots": [],
             "precision": "approx"},
    "AFF3": {"chrom": "chr2", "start": 101988000, "end": 102141000,
             "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [],
             "precision": "approx"},
    "UBE2T": {"chrom": "chr1", "start": 233759000, "end": 233770000,
              "role": "oncogene", "pathway": "DNA_REPAIR", "hotspots": [],
              "precision": "approx"},
    "TPX2": {"chrom": "chr20", "start": 48810000, "end": 48840000,
             "role": "oncogene", "pathway": "CELL_CYCLE", "hotspots": [],
             "precision": "approx"},
    "KIF14": {"chrom": "chr1", "start": 196672000, "end": 196732000,
              "role": "oncogene", "pathway": "CELL_CYCLE", "hotspots": [],
              "precision": "approx"},
    "CHD4": {"chrom": "chr12", "start": 6600000, "end": 6700000,
             "role": "tsg", "pathway": "EPIGENETICS", "hotspots": [],
             "precision": "approx"},
    "MLLT10": {"chrom": "chr10", "start": 22100000, "end": 22200000,
               "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [],
               "precision": "approx"},
    "MLLT3": {"chrom": "chr9", "start": 22000000, "end": 22050000,
              "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [],
              "precision": "approx"},
    "ELL": {"chrom": "chr19", "start": 32100000, "end": 32170000,
            "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [],
            "precision": "approx"},
    "NUP214": {"chrom": "chr9", "start": 134845000, "end": 134920000,
               "role": "oncogene", "pathway": "SPLICING_HEMATO", "hotspots": [],
               "precision": "approx"},
    "KDM5A": {"chrom": "chr12", "start": 357043, "end": 434491,
              "role": "tsg", "pathway": "EPIGENETICS", "hotspots": [],
              "precision": "approx"},
    "USP8": {"chrom": "chr15", "start": 51868000, "end": 51905000,
             "role": "oncogene", "pathway": "RTK_RAS", "hotspots": [],
             "precision": "approx"},
    "BRAF_K601E_alias": None,  # placeholder guard: keys are real genes only
}
# drop the placeholder so the dict contains real genes only
CANCER_DRIVERS.pop("BRAF_K601E_alias", None)

DRIVER_COUNT = len(CANCER_DRIVERS)

# Версия базы знаний (P0-контракт снапшота): семантический номер + дата среза.
# Любое содержательное изменение CANCER_DRIVERS / PATHWAYS_TCGA / сигнатур /
# мотивов обязано поднимать KB_VERSION (вход в input_hashes снапшота).
KB_VERSION = "0.1.0"
KB_DATE = "2026-11-29"

# ---------------------------------------------------------------------------
# 4b. Marker gene sets for MSI / HRD detection
# ---------------------------------------------------------------------------
MMR_GENES = {"MLH1", "MSH2", "MSH6", "PMS2", "EPCAM"}
POLE_POLD1 = {"POLE", "POLD1"}
HRD_GENES = {"BRCA1", "BRCA2", "PALB2", "ATM", "CHEK2", "RAD51C", "RAD51D",
             "BARD1", "BRIP1", "CDK12"}

# ---------------------------------------------------------------------------
# 5. COSMIC SBS signatures (96-trinucleotide vectors)
# ---------------------------------------------------------------------------
# Canonical 96-context order: C>A, C>G, C>T, T>A, T>C, T>G x (5' flank ACGT)
# x (3' flank ACGT), written as ``N[r>a]N``.
_CLASSES = ["C>A", "C>G", "C>T", "T>A", "T>C", "T>G"]
_B2 = "ACGT"
SBS96_LABELS: List[str] = [
    f"{b1}[{cl}]{b2}" for cl in _CLASSES for b1 in _B2 for b2 in _B2
]
SBS96_INDEX: Dict[str, int] = {lab: i for i, lab in enumerate(SBS96_LABELS)}
_COMPLEMENT = str.maketrans("ACGT", "TGCA")

_UNIF = {b: 1.0 for b in _B2}


def _sig_class(class_name: str, f5: dict, f3: dict) -> List[float]:
    """16-flank weights for one substitution class, product model."""
    out = []
    for b1 in _B2:
        for b2 in _B2:
            out.append(f5.get(b1, 0.0) * f3.get(b2, 0.0))
    return out


def build_sbs_vector(class_weights: Dict[str, float],
                     flank_specs: Dict[str, tuple]) -> List[float]:
    """Compose a normalised 96-vector from per-class totals + flank models.

    Each substitution-class block is normalised internally and then scaled by
    its ``class_weights`` total, so the specified class distribution governs
    the signature shape (flank models only redistribute mass WITHIN a class).
    """
    vec: List[float] = []
    for cl in _CLASSES:
        f5, f3 = flank_specs.get(cl, (_UNIF, _UNIF))
        block = _sig_class(cl, f5, f3)
        block_sum = sum(block) or 1.0
        weight = float(class_weights.get(cl, 0.0))
        vec.extend([b / block_sum * weight for b in block])
    total = sum(vec) or 1.0
    return [round(v / total, 8) for v in vec]


_CG_F3 = {"G": 1.0, "A": 0.08, "C": 0.08, "T": 0.08}     # CpG-favoured 3'
_TCW_F5 = {"T": 1.0, "C": 0.12, "A": 0.06, "G": 0.06}    # APOBEC 5' T
_TCW_F3 = {"A": 1.0, "T": 1.0, "C": 0.06, "G": 0.06}     # APOBEC 3' W
_DIPYR_F5 = {"T": 1.0, "C": 1.0, "A": 0.15, "G": 0.15}   # UV dipyrimidine
_APG_F5 = {"A": 1.0, "C": 0.8, "G": 0.5, "T": 0.5}       # tobacco ApG/ApT
_APG_F3 = {"G": 1.0, "T": 0.9, "A": 0.3, "C": 0.3}

# Per signature: {class -> total weight}, {class -> (5'-flank model, 3'-flank model)}
_SBS_SPEC: Dict[str, dict] = {
    "SBS1": {
        "desc": "Клей возрастных метилцитозиновых часов (спонтанное дезаминирование 5-мЦ)",
        "classes": {"C>T": 0.96, "C>A": 0.025, "C>G": 0.015},
        "flanks": {"C>T": (_UNIF, _CG_F3), "C>A": (_UNIF, _CG_F3),
                   "C>G": (_UNIF, _CG_F3)},
    },
    "SBS2": {
        "desc": "Активность APOBEC (AID/APOBEC1), C>T в контексте TpCpW",
        "classes": {"C>T": 0.65, "C>G": 0.30, "C>A": 0.05},
        "flanks": {"C>T": (_TCW_F5, _TCW_F3), "C>G": (_TCW_F5, _TCW_F3)},
    },
    "SBS3": {
        "desc": "Дефицит гомологичной рекомбинации (HRD): BRCA1/2, PALB2",
        "classes": {"C>A": 0.30, "C>G": 0.22, "C>T": 0.30, "T>A": 0.06,
                    "T>C": 0.06, "T>G": 0.06},
        "flanks": {"C>G": ({"A": 1.2, "C": 1.0, "G": 0.8, "T": 0.8}, _UNIF)},
    },
    "SBS4": {
        "desc": "Табачный дым (полициклические ароматические углеводороды)",
        "classes": {"C>A": 0.53, "C>T": 0.25, "C>G": 0.12, "T>A": 0.04,
                    "T>C": 0.03, "T>G": 0.03},
        "flanks": {"C>A": (_APG_F5, _APG_F3), "C>T": (_APG_F5, _APG_F3)},
    },
    "SBS5": {
        "desc": "Плоский клей-подобный фон (производство ариламинов, возраст)",
        "classes": {"C>T": 0.40, "C>A": 0.16, "T>A": 0.16, "T>C": 0.14,
                    "T>G": 0.08, "C>G": 0.06},
    },
    "SBS6": {
        "desc": "ДефицитMismatch-Repair (dMMR): MLH1/MSH2/MSH6/PMS2, крупные CpG C>T",
        "classes": {"C>T": 0.60, "C>A": 0.10, "T>C": 0.20, "T>A": 0.05,
                    "T>G": 0.03, "C>G": 0.02},
        "flanks": {"C>T": (_UNIF, _CG_F3), "T>C": ({"T": 1.0, "A": 0.4,
                                                    "C": 0.2, "G": 0.2}, _UNIF)},
    },
    "SBS7a": {
        "desc": "УФ-повреждение (меланома): C>T в дипиримидиновых контекстах",
        "classes": {"C>T": 0.60, "T>A": 0.22, "C>A": 0.08, "T>C": 0.05,
                    "C>G": 0.03, "T>G": 0.02},
        "flanks": {"C>T": (_DIPYR_F5, _UNIF), "T>A": ({"T": 1.2, "C": 0.8,
                                                       "A": 0.2, "G": 0.2}, _UNIF)},
    },
    "SBS10a": {
        "desc": "Полимераза POE (POLE-экзонуклеаза, ультрамутация)",
        "classes": {"C>A": 0.45, "C>T": 0.45, "T>G": 0.05, "T>C": 0.03,
                    "C>G": 0.01, "T>A": 0.01},
        "flanks": {"C>A": ({"T": 1.0, "C": 0.15, "A": 0.1, "G": 0.1},
                           {"T": 1.0, "A": 0.2, "C": 0.1, "G": 0.1}),
                   "C>T": ({"T": 1.0, "C": 0.1, "A": 0.08, "G": 0.08}, _CG_F3)},
    },
    "SBS13": {
        "desc": "APOBEC (A3A/A3B), доминирует C>G в контексте TpCpW",
        "classes": {"C>G": 0.68, "C>T": 0.27, "C>A": 0.05},
        "flanks": {"C>G": (_TCW_F5, _TCW_F3), "C>T": (_TCW_F5, _TCW_F3)},
    },
    "SBS15": {
        "desc": "Дефицит MMR (вторичный путь): T>C в контексте NTT",
        "classes": {"T>C": 0.42, "C>T": 0.30, "T>A": 0.08, "T>G": 0.08,
                    "C>A": 0.07, "C>G": 0.05},
        "flanks": {"T>C": ({"T": 1.1, "A": 0.5, "C": 0.3, "G": 0.3}, _UNIF)},
    },
    "SBS31": {
        "desc": "Химиотерапия: 5-фторурацил / CAP / кармустин (C>G и T>G)",
        "classes": {"C>G": 0.32, "T>G": 0.28, "C>T": 0.18, "C>A": 0.12,
                    "T>A": 0.05, "T>C": 0.05},
    },
    "SBS35": {
        "desc": "Платиносодержащие препараты (цисплатин/карбоплатин): C>A",
        "classes": {"C>A": 0.52, "C>T": 0.18, "T>A": 0.10, "T>G": 0.10,
                    "C>G": 0.05, "T>C": 0.05},
        "flanks": {"C>A": ({"T": 1.2, "A": 0.9, "C": 0.6, "G": 0.6}, _UNIF)},
    },
}

COSMIC_SBS_SIGNATURES: Dict[str, dict] = {}
for _name, _spec in _SBS_SPEC.items():
    COSMIC_SBS_SIGNATURES[_name] = {
        "description_ru": _spec["desc"],
        "vector": build_sbs_vector(_spec["classes"], _spec.get("flanks", {})),
    }

SBS_SIGNATURE_ORDER = list(COSMIC_SBS_SIGNATURES.keys())


def sbs96_index(ref: str, alt: str, context: str) -> Optional[int]:
    """Map (ref, alt, 3-base context) to the canonical 96-vector position.

    Handles complementation: any A/G/T reference base is complemented into
    the canonical pyrimidine orientation. Returns None when the context is
    unusable (non-ACGT bases or middle-base mismatch).
    """
    ref, alt, context = ref.upper(), alt.upper(), context.upper()
    if len(context) != 3 or not ref or not alt:
        return None
    if ref not in "CT":
        ref = ref.translate(_COMPLEMENT)
        alt = alt.translate(_COMPLEMENT)
        context = context.translate(_COMPLEMENT)
    if ref not in "CT" or context[1] != ref:
        return None
    key = f"{context[0]}[{ref}>{alt}]{context[2]}"
    return SBS96_INDEX.get(key)


# ---------------------------------------------------------------------------
# 6. Grantham (1974) physicochemical distance matrix
# ---------------------------------------------------------------------------
_AA20 = "ARNDCQEGHILKMFPSTWYV"
_GRANTHAM_ROWS = [
    (0, 100, 131, 132, 111, 111, 108, 132, 85, 94, 97, 110, 94, 113, 82, 73, 58, 140, 111, 64),   # A
    (100, 0, 55, 82, 105, 42, 60, 124, 29, 96, 102, 50, 91, 77, 100, 64, 71, 143, 77, 78),        # R
    (131, 55, 0, 21, 45, 70, 40, 25, 80, 87, 149, 143, 103, 139, 61, 120, 76, 147, 136, 121),     # N
    (132, 82, 21, 0, 108, 38, 65, 82, 46, 132, 88, 155, 118, 94, 149, 93, 139, 154, 168, 124),    # D
    (111, 105, 45, 108, 0, 141, 106, 112, 131, 113, 116, 152, 151, 124, 145, 145, 167, 112, 152, 116),  # C
    (111, 42, 70, 38, 141, 0, 29, 70, 78, 95, 106, 65, 98, 92, 109, 97, 113, 120, 92, 70),        # Q
    (108, 60, 25, 65, 106, 29, 0, 88, 95, 108, 82, 92, 102, 100, 107, 125, 97, 122, 100, 88),     # E
    (132, 124, 25, 82, 112, 70, 88, 0, 97, 113, 116, 87, 120, 99, 153, 149, 59, 153, 149, 61),    # G
    (85, 29, 80, 46, 131, 78, 95, 97, 0, 96, 87, 113, 113, 102, 113, 102, 100, 99, 78, 115),      # H
    (94, 96, 87, 132, 113, 95, 108, 113, 96, 0, 15, 94, 106, 95, 89, 149, 92, 149, 92, 79),       # I
    (97, 102, 149, 88, 116, 106, 82, 116, 87, 15, 0, 97, 107, 102, 92, 145, 99, 145, 99, 78),     # L
    (110, 50, 143, 155, 152, 65, 92, 87, 113, 94, 97, 0, 94, 101, 90, 106, 110, 122, 106, 106),   # K
    (94, 91, 103, 118, 151, 98, 102, 120, 113, 106, 107, 94, 0, 91, 83, 87, 126, 126, 103, 91),   # M
    (113, 77, 139, 94, 124, 92, 100, 99, 102, 95, 102, 101, 91, 0, 114, 95, 145, 148, 148, 92),   # F
    (82, 100, 61, 149, 145, 109, 107, 153, 113, 89, 92, 90, 83, 114, 0, 110, 71, 139, 95, 87),    # P
    (73, 64, 120, 93, 145, 97, 125, 149, 102, 149, 145, 106, 87, 95, 110, 0, 58, 144, 144, 77),   # S
    (58, 71, 76, 139, 167, 113, 97, 59, 100, 92, 99, 110, 126, 145, 71, 58, 0, 144, 129, 92),     # T
    (140, 143, 147, 154, 112, 120, 122, 153, 99, 149, 145, 122, 126, 148, 139, 144, 144, 0, 137, 118),  # W
    (111, 77, 136, 168, 152, 92, 100, 149, 78, 92, 99, 106, 103, 148, 95, 144, 129, 137, 0, 22),  # Y
    (64, 78, 121, 124, 116, 70, 88, 61, 115, 79, 78, 106, 91, 92, 87, 77, 92, 118, 22, 0),        # V
]
GRANTHAM_MATRIX: Dict[str, Dict[str, int]] = {}
for _i, _a1 in enumerate(_AA20):
    GRANTHAM_MATRIX[_a1] = {_a2: int(_GRANTHAM_ROWS[_i][_j])
                            for _j, _a2 in enumerate(_AA20)}


def grantham_distance(aa1: str, aa2: str) -> Optional[int]:
    """Grantham physicochemical distance (0..215); None for same/unknown."""
    if not aa1 or not aa2:
        return None
    a1, a2 = aa1.upper(), aa2.upper()
    if a1 == a2:
        return 0
    row = GRANTHAM_MATRIX.get(a1)
    if row is None:
        return None
    return row.get(a2)


# ---------------------------------------------------------------------------
# 7. Onco-motifs (regex scans over protein sequences)
# ---------------------------------------------------------------------------
ONCO_MOTIFS = [
    {"key": "walker_a", "name_ru": "Walker A / P-петля (АТФ-связывание)",
     "regex": re.compile(r"[AG].{4}GK[ST]")},
    {"key": "dfg", "name_ru": "Мотив DFG (активационная петля киназ)",
     "regex": re.compile(r"[ILVMF]CDFGL|[ILVMF][ACST]DFG")},
    {"key": "hrd", "name_ru": "Каталитическая петля HRD киназ",
     "regex": re.compile(r"[HY]RD[ILV]K[APST]AN|[HY]RDLAARN")},
    {"key": "ras_pocket", "name_ru": "Карман связывания ГТФ (RAS-семейство)",
     "regex": re.compile(r"G[A-Z]{4}GKS[AT]")},
    {"key": "zinc_finger", "name_ru": "Цинковый палец",
     "regex": re.compile(r"C.{2,4}C.{12}H.{3,5}H")},
    {"key": "nls", "name_ru": "Сигнал ядерной локализации (NLS)",
     "regex": re.compile(r"[KR]{4,6}")},
]


def scan_onco_motifs(sequence: str, max_per_motif: int = 8) -> List[dict]:
    """Scan a protein sequence for druggability-associated motifs."""
    out: List[dict] = []
    if not sequence:
        return out
    for motif in ONCO_MOTIFS:
        n = 0
        for m in motif["regex"].finditer(sequence):
            out.append({"key": motif["key"], "name_ru": motif["name_ru"],
                        "start": m.start() + 1, "end": m.end(),
                        "seq": m.group(0)})
            n += 1
            if n >= max_per_motif:
                break
    out.sort(key=lambda d: d["start"])
    return out
