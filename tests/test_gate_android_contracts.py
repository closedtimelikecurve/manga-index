# -*- coding: utf-8 -*-
"""F009 双端静态契约守门：正例、反例与棘轮守卫。

「防自欺」那几条比正例更重要：正则一旦失效，字段 / 端点 / 语言包都扫成 0，
差集自然为空，闸门会假绿——与语言包分片守卫曾经认不出死键是同一类事故。
已知缺口清单也必须有守卫，否则修好了漂移却留着登记，豁免会永久沉淀下来。
"""
import importlib.util
import os
from functools import lru_cache

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODULE = os.path.join(ROOT, "scripts", "gate_android_contracts.py")


@lru_cache(maxsize=1)
def _gate():
    spec = importlib.util.spec_from_file_location("_contracts_under_test", MODULE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@lru_cache(maxsize=1)
def _facts():
    """全仓扫描较重（77 个后端模块 + 27 个 kt），14 条用例共用一份快照。"""
    g = _gate()
    d, layers, defs, levels = g.collect(ROOT)
    return g, d, layers, defs, levels


def test_real_repository_has_no_new_drift():
    assert _gate().check(ROOT) == []


def test_f009_is_wired_into_the_main_gate():
    """接进 check() 才会被全量 pytest 兜住；只写模块不接线等于没有守门。"""
    with open(os.path.join(ROOT, "scripts", "quality_gate.py"), encoding="utf-8") as f:
        src = f.read()
    assert "gate_android_contracts.check(ROOT)" in src


def test_scanners_see_enough_to_not_be_vacuously_green():
    _, d, layers, defs, _ = _facts()
    assert len(d["kt_files"]) >= 8
    assert len(d["fields_all"]) >= 150
    assert len(d["ends_all"]) >= 40
    assert len(d["routes"]) >= 60
    assert len(d["words"]) >= 2000
    assert len(layers) >= 15
    assert len(defs) >= 15


def test_layers_and_definitions_are_exactly_the_same_set():
    _, _, layers, defs, _ = _facts()
    assert set(layers) == defs
    assert len(layers) == len(set(layers))


def test_api_levels_match_between_app_and_panel():
    _, _, _, _, levels = _facts()
    assert levels[0] == levels[1]
    assert levels[0] >= levels[2]


def test_gap_registry_stays_empty_and_real_repository_has_zero_drift():
    """棘轮走到终点：存量缺口已于 APP 3.7.115 清零，不许再往清单里加豁免。"""
    g, d, _, _, _ = _facts()
    assert set(g.KNOWN_ENDPOINT_GAPS) <= d["endpoints"], "端点登记里有已不漂移的项，请删掉"
    assert set(g.KNOWN_FIELD_GAPS) <= d["fields"], "字段登记里有已不漂移的项，请删掉"
    assert not d["endpoints"] and not d["fields"], "存量漂移已清零，新漂移应直接修而非登记豁免"


def test_gap_filter_still_hides_only_explicitly_registered_drift():
    """清单清空后仍要守机制：注入假漂移，验证「登记了才隐藏、没登记照样报」。"""
    g, d, layers, defs, levels = _facts()
    d2 = dict(d, endpoints=d["endpoints"] | {"/api/ghost"},
              fields=d["fields"] | {"ghostField"})
    all_bad = g.violations(d2, layers, defs, levels)
    assert any("/api/ghost" in m for m in all_bad)
    assert any("ghostField" in m for m in all_bad)
    filtered = g.violations(d2, layers, defs, levels,
                            known_ep={"/api/ghost": "test"}, known_field={"ghostField": "test"})
    assert not any("/api/ghost" in m for m in filtered)
    assert not any("ghostField" in m for m in filtered)
    assert len(all_bad) - len(filtered) == 2


def test_new_endpoint_and_new_field_are_reported():
    g, d, layers, defs, levels = _facts()
    d2 = dict(d, endpoints=d["endpoints"] | {"/api/ghost"})
    assert any("/api/ghost" in m for m in g.violations(d2, layers, defs, levels))
    d3 = dict(d, fields=d["fields"] | {"ghostField"})
    assert any("ghostField" in m for m in g.violations(d3, layers, defs, levels))


def test_empty_side_is_reported_instead_of_silently_green():
    g, d, layers, defs, levels = _facts()
    d2 = dict(d, words=set())
    assert any("无法判定" in m for m in g.violations(d2, layers, defs, levels))


def test_layer_mismatch_variants_are_all_reported():
    g, _, layers, defs, _ = _facts()
    assert not g.check_layers(layers, defs)
    assert any("没登记进 LAYERS" in m for m in g.check_layers(layers[:-1], defs))
    assert any("不存在的语言包" in m for m in g.check_layers(layers + ["I18N_GHOST"], defs))
    assert any("重复项" in m for m in g.check_layers(layers + [layers[0]], defs))
    assert g.check_layers([], defs)


def test_level_mismatch_variants_are_all_reported():
    g = _gate()
    assert not g.check_levels(1, 1, 1)
    assert any("不一致" in m for m in g.check_levels(2, 1, 1))
    assert any("低于" in m for m in g.check_levels(0, 1, 1))
    assert g.check_levels(None, 1, 1)


def test_route_matching_normalizes_trailing_slash_and_flask_params():
    g = _gate()
    routes = {"/api/theme/gallery", "/api/theme/gallery/<name>"}
    assert g.route_covers("/api/theme/gallery/", routes)
    assert g.route_covers("/api/theme/gallery", routes)
    assert not g.route_covers("/api/nope", routes)


def test_field_regex_takes_only_the_first_argument(tmp_path):
    """optString("kind", "wnacg") 的默认值不是字段，抓进来就是误报。"""
    p = tmp_path / "ApiSample.kt"
    p.write_text('val a = o.optString("kind", "wnacg")\n'
                 'val b = o.optJSONArray("items")\n'
                 'val c = JSONObject().put("safe_covers", on)\n', encoding="utf-8")
    fields, _ = _gate().scan_kt([str(p)], ROOT)
    assert fields == {"kind", "items", "safe_covers"}


def test_endpoint_regex_finds_get_post_and_concatenated_prefix(tmp_path):
    p = tmp_path / "ApiSample.kt"
    p.write_text('val a = getJson("/api/config")\n'
                 'val b = postJson("/api/crawl/start", body)\n'
                 'val c = "/api/theme/gallery/" + name\n', encoding="utf-8")
    _, ends = _gate().scan_kt([str(p)], ROOT)
    assert ends == {"/api/config", "/api/crawl/start", "/api/theme/gallery/"}
