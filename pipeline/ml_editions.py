"""Registry of ICLR, ICML and NeurIPS editions: where each official paper list is, and official counts."""

PMLR_ICML_VOLUMES = {2013: 28, 2014: 32, 2015: 37, 2016: 48, 2017: 70, 2018: 80,
                     2019: 97, 2020: 119, 2021: 139, 2022: 162, 2023: 202,
                     2024: 235, 2025: 267, 2026: 306}

# Edition registry. `expected` anchors are official counts for the included
# track set, each with its source; a count alone never passes the membership
# gate -- every row must also carry a publisher membership ID.
EDITIONS = {
    ("iclr", 2016): {
        "adapter": "iclr_2016_archive",
        "url": "https://iclr.cc/archive/www/2016.html",
        "include_tracks": ["Conference"],
        "s2_venue": "ICLR",
        "expected": [{"count": 80, "scope": "included",
                      "source": "https://iclr.cc/archive/www/lib/exe/fetch.php%3Fmedia%3Diclr2016%3Aopening.pdf",
                      "note": "Senior program chair's opening slides, conference track (slide 2)."}],
    },
    ("iclr", 2026): {
        "adapter": "proceedings_listing",
        "url": "https://proceedings.iclr.cc/paper_files/paper/2026",
        "include_tracks": ["Conference"],
        "s2_venue": "ICLR",
        "openreview_venueid": "ICLR.cc/2026/Conference",
        "expected": [
            {"count": 5351, "scope": "included", "source": "https://proceedings.iclr.cc/paper_files/paper/2026"},
            {"count": 5357, "scope": "included", "source": "https://media.iclr.cc/Conferences/ICLR2026/ICLR2026_Fact_Sheet.pdf"},
        ],
    },
    ("iclr", 2025): {
        "adapter": "proceedings_listing",
        "url": "https://proceedings.iclr.cc/paper_files/paper/2025",
        "include_tracks": ["Conference"],
        "s2_venue": "ICLR",
        "openreview_venueid": "ICLR.cc/2025/Conference",
        "expected": [
            {"count": 3703, "scope": "included", "source": "https://proceedings.iclr.cc/paper_files/paper/2025"},
            {"count": 3704, "scope": "included", "source": "https://media.iclr.cc/Conferences/ICLR2025/ICLR2025_Fact_Sheet.pdf",
             "note": "Reconciled 2026-10-30: authenticated OpenReview lists 3,703 accepted notes, matching the book paper-for-paper (7 retitled at camera-ready). No accepted record accounts for the 3,704th; treat as a post-fact-sheet change."},
        ],
    },
    ("iclr", 2024): {
        "adapter": "proceedings_listing",
        "url": "https://proceedings.iclr.cc/paper_files/paper/2024",
        "include_tracks": ["Conference"],
        "s2_venue": "ICLR",
        "openreview_venueid": "ICLR.cc/2024/Conference",
        "expected": [
            {"count": 2260, "scope": "included", "source": "https://proceedings.iclr.cc/paper_files/paper/2024"},
            {"count": 2260, "scope": "included", "source": "https://media.iclr.cc/Conferences/ICLR2024/ICLR2024-Fact_Sheet.pdf"},
        ],
    },
    ("neurips", 2025): {
        "adapter": "proceedings_listing",
        "url": "https://proceedings.neurips.cc/paper_files/paper/2025/vol38-main-conference",
        # User decision 2026-10-29: Conference + Datasets & Benchmarks;
        # Position Paper and Creative AI tracks excluded.
        "include_tracks": ["Conference", "Datasets_and_Benchmarks_Track"],
        "s2_venue": "NeurIPS",
        "crossref_doi": {"prefix": "10.52202", "container_title": "Advances in Neural Information Processing Systems 38"},
        "expected": [
            {"count": 5290, "scope": "track:Conference", "source": "https://media.neurips.cc/Conferences/NeurIPS2025/press/NeurIPS2025-Fact_Sheet.pdf"},
            {"count": 5823, "scope": "all", "source": "https://proceedings.neurips.cc/paper_files/paper/2025/vol38-main-conference"},
        ],
    },
}
_NEURIPS_COUNTS = {
    2020: [
        {"count": 1898, "scope": "track:Conference",
         "source": "https://neurips.cc/media/Press/NeurIPS_2020-Fact_Sheet.pdf"},
    ],
    # The 2021 fact sheet counts 2,334 main-track papers. The Datasets &
    # Benchmarks papers are listed separately at
    # https://datasets-benchmarks-proceedings.neurips.cc/paper_files/paper/2021
    # with round1/round2 labels; the official accepted count is 174
    # (https://blog.neurips.cc/2021/11/19/announcing-the-neurips-2021-datasets-and-benchmarks-track-papers/).
    2021: [
        {"count": 2334, "scope": "track:Conference",
         "source": "https://neurips.cc/media/Press/NeurIPS_2021-Fact_Sheet.pdf"},
        {"count": 174, "scope": "track:Datasets_and_Benchmarks",
         "source": "https://blog.neurips.cc/2021/11/19/announcing-the-neurips-2021-datasets-and-benchmarks-track-papers/"},
    ],
    2022: [
        {"count": 2672, "scope": "track:Conference",
         "source": "https://blog.neurips.cc/2022/11/22/getting-ready-for-neurips-3-2022-conference-highlights/"},
        {"count": 163, "scope": "track:Datasets_and_Benchmarks",
         "source": "https://blog.neurips.cc/2022/11/25/get-ready-for-the-neurips-2022-datasets-and-benchmarks-track/"},
    ],
    # Official counts of accepted papers. The proceedings listing has 4,493
    # (4,034 + 459); the fact sheet says 4,497 (4,037 + 460).
    2023: [
        {"count": 3218, "scope": "track:Conference",
         "source": "https://media.neurips.cc/Conferences/NeurIPS2023/NeurIPS2023-Fact_Sheet.pdf"},
        {"count": 322, "scope": "track:Datasets_and_Benchmarks",
         "source": "https://media.neurips.cc/Conferences/NeurIPS2023/NeurIPS2023-Fact_Sheet.pdf"},
        {"count": 3540, "scope": "included",
         "source": "https://media.neurips.cc/Conferences/NeurIPS2023/NeurIPS2023-Fact_Sheet.pdf"},
    ],
    2024: [
        {"count": 4037, "scope": "track:Conference",
         "source": "https://media.neurips.cc/Conferences/NeurIPS2024/NeurIPS2024-Fact_Sheet.pdf"},
        {"count": 460, "scope": "track:Datasets_and_Benchmarks_Track",
         "source": "https://media.neurips.cc/Conferences/NeurIPS2024/NeurIPS2024-Fact_Sheet.pdf"},
        {"count": 4497, "scope": "included",
         "source": "https://media.neurips.cc/Conferences/NeurIPS2024/NeurIPS2024-Fact_Sheet.pdf"},
    ],
}
for _year in range(2016, 2025):
    EDITIONS[("neurips", _year)] = {
        "adapter": "proceedings_listing",
        "url": f"https://proceedings.neurips.cc/paper_files/paper/{_year}",
        "include_tracks": ["Conference", "Datasets_and_Benchmarks", "Datasets_and_Benchmarks_Track"],
        "s2_venue": "NeurIPS",
        "expected": _NEURIPS_COUNTS.get(_year, []),
    }
EDITIONS[("neurips", 2021)]["extra_urls"] = [
    "https://datasets-benchmarks-proceedings.neurips.cc/paper_files/paper/2021",
]
_ICML_COUNTS = {
    2021: [{"count": 1184, "scope": "included",
            "source": "https://icml.cc/Conferences/2021/AcceptedPapersInitial",
            "note": "The conference's accepted-papers page reports '(1184 events)'; Mila's announcement gives the same 1,184 of 5,513 submissions."}],
    2024: [{"count": 2600, "scope": "included",
            "source": "https://media.icml.cc/Conferences/ICML2024/ICML2024_Fact_Sheet.pdf",
            "note": "The fact sheet says the main track has 'over 2600' papers."}],
    2025: [{"count": 3333, "scope": "included",
            "source": "https://media.icml.cc/Conferences/ICML2025/ICML2025_Fact_Sheet.pdf",
            "note": "3,260 main-track papers plus 73 position papers. PMLR v267 prints both with no track "
                    "label (its 73 'Position:' titles); position papers count, as they do in ICML 2024's "
                    "volume and anchor."}],
    2026: [{"count": 6552, "scope": "included",
            "source": "https://media.icml.cc/Conferences/ICML2026/ICML2026_Fact_Sheet.pdf",
            "note": "PMLR v306 lists the same 6,552 papers, position papers included, as in 2024 and 2025."}],
}
for _year, _volume in PMLR_ICML_VOLUMES.items():
    EDITIONS[("icml", _year)] = {
        "adapter": "pmlr_bib",
        "url": f"https://proceedings.mlr.press/v{_volume}/assets/bib/bibliography.bib",
        "volume": _volume,
        "include_tracks": ["Conference"],
        "s2_venue": "ICML",
        "expected": _ICML_COUNTS.get(_year, []),
    }
_ICLR_COUNTS = {
    2021: [{"count": 860, "scope": "included", "source": "https://iclr.cc/media/Press/ICLR_2021_Fact_Sheet.pdf"}],
    2022: [{"count": 1095, "scope": "included", "source": "https://iclr.cc/media/Press/ICLR_2022_Fact_Sheet.pdf"}],
    2023: [{"count": 1574, "scope": "included", "source": "https://media.iclr.cc/Conferences/ICLR2023/ICLR2023-Fact_Sheet.pdf"}],
}
for _year in range(2017, 2024):
    _group = f"ICLR.cc/{_year}/{'conference' if _year == 2017 else 'Conference'}"
    EDITIONS[("iclr", _year)] = {
        "adapter": "openreview_api",
        "url": f"https://openreview.net/group?id={_group}",
        "invitation": f"{_group}/-/{'submission' if _year == 2017 else 'Blind_Submission'}",
        "include_tracks": ["Conference"],
        "s2_venue": "ICLR",
        "expected": _ICLR_COUNTS.get(_year, []),
    }
