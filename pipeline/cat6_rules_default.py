"""Seed CAT6 rules — mapped 1:1 from the existing V_CAT6_LIST view CASE
statement. First run of the app produces the same CAT6_LIST output as the
Oracle view. Edit these rules from the UI ("Rules · CAT6 filter" drawer view)
instead of modifying the view SQL.

Rule schema
-----------
{
  "label":    "human-readable name shown in UI",
  "cat6_in":  ["value1", "value2", ...],   # rule targets these CAT6 values
  "when_any": [                            # optional list of store-side clauses
      {"col": "STORE_GRADE", "op": "eq",   "value":  "A+"},
      {"col": "DISTRICT",    "op": "in",   "values": ["NORTH"]},
      {"col": "FESTIVAL_GROUPING", "op": "like", "value": "%EID%"},
  ],
  "result":  "Y",
}

Rule fires when:  CAT6 ∈ cat6_in  AND  (any clause in when_any matches)
If when_any is empty → CAT6 membership alone fires the rule.
Rows unmatched by any rule get `cat6_rules.default` (usually "N").
"""

DEFAULT_CAT6_RULES = {
    "enabled": True,
    "default": "N",
    "rules": [
        {
            "label": "EID festival",
            "cat6_in": ["BRNZ|BB|EID", "EID", "EID SPL"],
            "when_any": [{"col": "FESTIVAL_GROUPING", "op": "like", "value": "%EID%"}],
            "result": "Y",
        },
        {
            "label": "A+ grade",
            "cat6_in": ["A+"],
            "when_any": [{"col": "STORE_GRADE", "op": "eq", "value": "A+"}],
            "result": "Y",
        },
        {
            "label": "North or A+",
            "cat6_in": ["N|A+"],
            "when_any": [
                {"col": "STORE_GRADE", "op": "eq", "value": "A+"},
                {"col": "DISTRICT",    "op": "in", "values": ["NORTH"]},
            ],
            "result": "Y",
        },
        {
            "label": "North or A/A+",
            "cat6_in": ["N|A|A+"],
            "when_any": [
                {"col": "STORE_GRADE", "op": "in", "values": ["A+", "A"]},
                {"col": "DISTRICT",    "op": "in", "values": ["NORTH"]},
            ],
            "result": "Y",
        },
        {
            "label": "A/A+ grade",
            "cat6_in": ["A|A+", "A|A+|BB"],
            "when_any": [{"col": "STORE_GRADE", "op": "in", "values": ["A+", "A"]}],
            "result": "Y",
        },
        {
            "label": "A to B grade",
            "cat6_in": ["A|B"],
            "when_any": [{"col": "STORE_GRADE", "op": "in", "values": ["A+", "A", "B+", "B"]}],
            "result": "Y",
        },
        {
            "label": "Bihar + Assam",
            "cat6_in": ["BR|ASSAM"],
            "when_any": [{"col": "STATE", "op": "in", "values": ["ASSAM", "BIHAR"]}],
            "result": "Y",
        },
        {
            "label": "Assam / Tripura / Orissa / Jharkhand",
            "cat6_in": ["ASSAM|TRIPURA|OD|JH"],
            "when_any": [{"col": "STATE", "op": "in", "values": ["ASSAM", "TRIPURA", "ORISSA", "JHARKHAND"]}],
            "result": "Y",
        },
        {
            "label": "Nepal stores (JGB, NTV)",
            "cat6_in": ["NEPAL"],
            "when_any": [{"col": "STORE_NAME", "op": "in", "values": ["JGB", "NTV"]}],
            "result": "Y",
        },
        {
            "label": "North / NCR",
            "cat6_in": ["BRNZ|B1G1|N|NCR", "BRNZ|N|NCR", "TABL|N|NCR"],
            "when_any": [{"col": "DISTRICT", "op": "in", "values": ["NORTH", "NCR"]}],
            "result": "Y",
        },
        {
            "label": "Bihar",
            "cat6_in": ["BR", "BRNZ|B1G1|BR", "BRNZ|BB BHR", "BRNZ|BR"],
            "when_any": [{"col": "STATE", "op": "in", "values": ["BIHAR"]}],
            "result": "Y",
        },
        {
            "label": "Puja (NE + Bihar-Puja)",
            "cat6_in": ["BRNZ|POOJA|B1G1", "BRNZ|PUJA|COMP", "PUJA", "PUJA FESTIVE"],
            "when_any": [{"col": "DISTRICT", "op": "in", "values": ["NORTH EAST", "BIHAR-PUJA"]}],
            "result": "Y",
        },
        {
            "label": "Orissa / NE / East / Puja",
            "cat6_in": ["OD|NE|E|PUJA"],
            "when_any": [{"col": "DISTRICT", "op": "in", "values": ["NORTH EAST", "EAST", "BIHAR-PUJA"]}],
            "result": "Y",
        },
        {
            "label": "North / NCR / JK",
            "cat6_in": ["BRNZ|N|NCR|JK", "N|NCR|JK|BIG_SZ"],
            "when_any": [{"col": "DISTRICT", "op": "in", "values": ["NORTH", "NCR", "JK"]}],
            "result": "Y",
        },
        {
            "label": "NCR / JK",
            "cat6_in": ["NCR|JK|RAJ|BIG_SZ"],
            "when_any": [{"col": "DISTRICT", "op": "in", "values": ["NCR", "JK"]}],
            "result": "Y",
        },
        {
            "label": "Bihar + Orissa",
            "cat6_in": ["BR|OD"],
            "when_any": [{"col": "STATE", "op": "in", "values": ["ORISSA", "BIHAR"]}],
            "result": "Y",
        },
        {
            "label": "PNA / KTH / KPC stores",
            "cat6_in": ["BRNZ|BB|KTH,PNA,KPC"],
            "when_any": [{"col": "STORE_NAME", "op": "in", "values": ["PNA", "KTH", "KPC"]}],
            "result": "Y",
        },
        {
            "label": "Bihar + UP",
            "cat6_in": ["BR|UP", "BR|UP|BB"],
            "when_any": [{"col": "STATE", "op": "in", "values": ["UP", "BIHAR"]}],
            "result": "Y",
        },
        {
            "label": "UP + Bihar + Orissa",
            "cat6_in": ["OD|UP|BR", "BR|UP|OD"],
            "when_any": [{"col": "STATE", "op": "in", "values": ["UP", "BIHAR", "ORISSA"]}],
            "result": "Y",
        },
        {
            "label": "Jammu Kashmir stores",
            "cat6_in": ["BRNZ|BB|JK", "JK", "JK|B1G1", "TABL|JK", "BRNZ|JK", "TABL|B1G1|JK"],
            "when_any": [{"col": "DISTRICT", "op": "eq", "value": "JK"}],
            "result": "Y",
        },
        {
            "label": "JK or A/A+",
            "cat6_in": ["TABL|A|A+|JK"],
            "when_any": [
                {"col": "DISTRICT",    "op": "eq", "value": "JK"},
                {"col": "STORE_GRADE", "op": "in", "values": ["A", "A+"]},
            ],
            "result": "Y",
        },
        {
            "label": "Delhi or JK",
            "cat6_in": ["DELHI|JK"],
            "when_any": [
                {"col": "DISTRICT", "op": "eq", "value": "JK"},
                {"col": "STATE",    "op": "eq", "value": "NEW DELHI"},
            ],
            "result": "Y",
        },
        {
            "label": "Katihar (KHR store)",
            "cat6_in": ["KATIHAR"],
            "when_any": [{"col": "STORE_NAME", "op": "eq", "value": "KHR"}],
            "result": "Y",
        },
        {
            "label": "NCR cluster",
            "cat6_in": ["NCR|JK", "TABL |NCR|JK", "TABL|NCR|JK"],
            "when_any": [{"col": "CLUSTER_TYPE", "op": "eq", "value": "NCR"}],
            "result": "Y",
        },
        {
            "label": "NCR district",
            "cat6_in": ["NCR"],
            "when_any": [{"col": "DISTRICT", "op": "eq", "value": "NCR"}],
            "result": "Y",
        },
        {
            "label": "NCR cluster or North district",
            "cat6_in": ["BRNZ|B1G1|N|NCR|JK"],
            "when_any": [
                {"col": "CLUSTER_TYPE", "op": "eq", "value": "NCR"},
                {"col": "DISTRICT",     "op": "eq", "value": "NORTH"},
            ],
            "result": "Y",
        },
        {
            "label": "North district",
            "cat6_in": ["BRNZ|N"],
            "when_any": [{"col": "DISTRICT", "op": "eq", "value": "NORTH"}],
            "result": "Y",
        },
        {
            "label": "North East district",
            "cat6_in": ["NORTH EAST", "NE", "BRNZ|BB NORTH EAST"],
            "when_any": [{"col": "DISTRICT", "op": "eq", "value": "NORTH EAST"}],
            "result": "Y",
        },
        {
            "label": "Orissa state",
            "cat6_in": ["OD"],
            "when_any": [{"col": "STATE", "op": "eq", "value": "ORISSA"}],
            "result": "Y",
        },
        {
            "label": "North / CG / MP",
            "cat6_in": ["N|CG|MP"],
            "when_any": [
                {"col": "STATE",    "op": "in", "values": ["CH", "MP"]},
                {"col": "DISTRICT", "op": "in", "values": ["NORTH"]},
            ],
            "result": "Y",
        },
        {
            "label": "North East + North",
            "cat6_in": ["BRNZ|N|NE"],
            "when_any": [{"col": "DISTRICT", "op": "in", "values": ["NORTH EAST", "NORTH"]}],
            "result": "Y",
        },
        {
            "label": "Assam + Bihar + Jharkhand",
            "cat6_in": ["BR|JH|ASM", "BR|JH|ASM|BB"],
            "when_any": [{"col": "STATE", "op": "in", "values": ["ASSAM", "BIHAR", "JHARKHAND"]}],
            "result": "Y",
        },
        {
            "label": "Bihar + Jharkhand",
            "cat6_in": ["BR|JH|BB"],
            "when_any": [{"col": "STATE", "op": "in", "values": ["BIHAR", "JHARKHAND"]}],
            "result": "Y",
        },
        {
            "label": "Bihar + Jharkhand + UP",
            "cat6_in": ["BR|JH|UP", "BR|JH|UP|BB", "BR|UP|JH", "BR|UP|JH|BB"],
            "when_any": [{"col": "STATE", "op": "in", "values": ["BIHAR", "JHARKHAND", "UP"]}],
            "result": "Y",
        },
        {
            "label": "Bihar + UP + Assam",
            "cat6_in": ["BR|UP|ASM"],
            "when_any": [{"col": "STATE", "op": "in", "values": ["BIHAR", "ASSAM", "UP"]}],
            "result": "Y",
        },
        {
            "label": "Bihar + UP + Jharkhand + Assam",
            "cat6_in": ["BR|UP|JH|ASM", "BR|UP|JH|ASM|BB"],
            "when_any": [{"col": "STATE", "op": "in", "values": ["BIHAR", "ASSAM", "UP", "JHARKHAND"]}],
            "result": "Y",
        },
        {
            "label": "Unconditional pass tags (no store condition)",
            "cat6_in": [
                "-", "BRNZ", "BRNZ/B1G1", "BRNZ|B1G1", "NON_TABLE", "TABL", "TABL|BB",
                "XCLV", "BRNZ|BB", "BRNZ|JFM", "BRNZB1G1", "BRNZBB", "GOLD", "MMSM",
                "PLANNED ORDER|SS25", "SLVR", "BRNZ|BB GOLD", "BRNZ|COMP",
                "BRNZ|PUJA|COMP", "TABL|B1G1", "TABLB1G1", "TABLE", "JFM",
                "BRNZ|15% OFF", "TABL|JFM", "B1G1", "TABL|JAS|B1G1", "30%OFF",
                "TABL|GOLD", "BRNZ|JAS|B1G1", "B2G1FREE", "OLD-BARCODE_BRNZ|JFM",
                "GOLD|JFM", "FREE", "OLD-BARCODE_BRNZ", "BRNZ|BB|SPACE",
                "BRNZ|15%OFF", "OLD-BARCODE", "BRZN", "15% OFF", "BRNZ/JFM",
                "BRZN/BB", "OLD-BARCODE_B1G1", "READY", "TABL|COM",
                "PLANNED ORDER|SS26", "199/- B1 G1", "AW25", "BRNZ|50%OFF",
                "TABL|COMP", "PLANNED ORDER|SS24", "BRNZ|25% OFF", "30|F", "50%OFF",
                "LMPP", "SLVR|JFM", "OLD-BARCODE_JFM", " 51/- RS OFF", "20%OFF",
                "BRNZ|COM", "MIX", "UNDEFINED", "DUMMY", "OLD-BARCODE_SILVER",
                "SS26", "BRNZ|JAS", "OLD-BARCODE_50%OFF", "99", "TABL|SLVR",
                "PLANNED ORDER|AW25", "BRNZJFM", "COMBO PACK", "TABL|JAS", "25%OFF",
            ],
            "when_any": [],  # empty ⇒ CAT6 membership alone fires
            "result": "Y",
        },
    ],
}
