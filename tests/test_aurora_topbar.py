import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / 'packages' / 'aurora-platform'


class AuroraTopBarTests(unittest.TestCase):
    def test_packaging_and_schema_override(self):
        spec = (PKG / 'aurora-platform.spec').read_text()
        for name in (
            'aurora-topbar-extension.js',
            'aurora-topbar-geometry.js',
            'aurora-topbar-stylesheet.css',
            'aurora-topbar-metadata.json',
            'aurora-topbar-prefs.js',
            '60_aurora-topbar.gschema.override',
            'org.gnome.shell.extensions.aurora-topbar.gschema.xml',
            'aurora-gnome-topbar-enable',
            'aurora-gnome-topbar-enable.service',
        ):
            self.assertTrue((PKG / name).is_file(), f'missing {name}')
            self.assertRegex(spec, rf'(?m)^Source\d+: {re.escape(name)}$')

        self.assertIn(
            'Recommends: (aurora-gnome-topbar = %{version}-%{release} if gnome-shell)',
            spec,
        )
        files_block = spec.split('%files -n aurora-gnome-topbar', 1)[1].split('%changelog', 1)[0]
        for path in (
            '%{_datadir}/gnome-shell/extensions/aurora-topbar@aurorasilicon.org/extension.js',
            '%{_datadir}/gnome-shell/extensions/aurora-topbar@aurorasilicon.org/geometry.js',
            '%{_datadir}/gnome-shell/extensions/aurora-topbar@aurorasilicon.org/stylesheet.css',
            '%{_datadir}/gnome-shell/extensions/aurora-topbar@aurorasilicon.org/metadata.json',
            '%{_datadir}/gnome-shell/extensions/aurora-topbar@aurorasilicon.org/prefs.js',
            '%{_datadir}/glib-2.0/schemas/60_aurora-topbar.gschema.override',
            '%{_datadir}/glib-2.0/schemas/org.gnome.shell.extensions.aurora-topbar.gschema.xml',
            '%{_libexecdir}/aurora-gnome-topbar-enable',
            '%{_userunitdir}/aurora-gnome-topbar-enable.service',
            '%{_userunitdir}/graphical-session-pre.target.wants/aurora-gnome-topbar-enable.service',
        ):
            self.assertIn(path + '\n', files_block)

        meta = json.loads((PKG / 'aurora-topbar-metadata.json').read_text())
        self.assertEqual(meta['uuid'], 'aurora-topbar@aurorasilicon.org')
        self.assertEqual(meta['settings-schema'], 'org.gnome.shell.extensions.aurora-topbar')
        self.assertIn('50', meta['shell-version'])
        self.assertIn('51', meta['shell-version'])
        for mode in ('user', 'gdm', 'unlock-dialog', 'initial-setup'):
            self.assertIn(mode, meta['session-modes'])

        schema_xml = PKG / 'org.gnome.shell.extensions.aurora-topbar.gschema.xml'
        tree = ET.parse(schema_xml)
        schema = tree.find("./schema[@id='org.gnome.shell.extensions.aurora-topbar']")
        self.assertIsNotNone(schema)
        self.assertEqual(schema.attrib.get('path'), '/org/gnome/shell/extensions/aurora-topbar/')
        key = schema.find("./key[@name='match-cutout-height']")
        self.assertIsNotNone(key)
        self.assertEqual(key.attrib.get('type'), 'b')
        self.assertEqual((key.findtext('default') or '').strip(), 'true')
        layout_key = schema.find("./key[@name='layout']")
        self.assertIsNotNone(layout_key)
        self.assertEqual(layout_key.attrib.get('type'), 's')
        self.assertEqual((layout_key.findtext('default') or '').strip(), "'split'")
        choices = [c.attrib.get('value') for c in layout_key.findall('./choices/choice')]
        self.assertEqual(choices, ['split', 'right'])

        compiler = shutil.which('glib-compile-schemas')
        if compiler:
            with tempfile.TemporaryDirectory() as tmp:
                shutil.copy(schema_xml, Path(tmp) / schema_xml.name)
                res = subprocess.run(
                    [compiler, '--strict', '--dry-run', tmp],
                    capture_output=True, text=True,
                )
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

        override = (PKG / '60_aurora-topbar.gschema.override').read_text()
        self.assertIn('[org.gnome.shell]', override)
        self.assertIn("enabled-extensions=['aurora-topbar@aurorasilicon.org']", override)

    def test_no_model_gates_in_extension_sources(self):
        for name in ('aurora-topbar-extension.js', 'aurora-topbar-geometry.js', 'aurora-topbar-prefs.js'):
            text = (PKG / name).read_text()
            for forbidden in ('j713', 'j615', 'j616', 'j413', 'k114', 'k116', 'j700', 'panel-k114', 'panel-j'):
                self.assertNotIn(forbidden, text.lower(), f'per-model gate {forbidden} in {name}')

    def test_geometry_and_clock_splitting_in_node(self):
        node = shutil.which('node')
        self.assertIsNotNone(node, 'node is required to execute geometry.js unit tests')
        with tempfile.TemporaryDirectory() as tmp:
            geom_copy = Path(tmp) / 'aurora-topbar-geometry.mjs'
            geom_copy.write_text((PKG / 'aurora-topbar-geometry.js').read_text())
            geom_url = geom_copy.resolve().as_uri()
            script = f"""
import assert from 'node:assert/strict';
import {{
    KERNEL_PRIVACY_MARGIN_PX,
    SHELL_PRIVACY_MARGIN_LOGICAL,
    computeIndicatorKeepout,
    computeNativeIndicatorScale,
    computePanelHeight,
    computeSplitLayout,
    cornerXInset,
    deriveNotchBandCutout,
    isValidCutout,
    normalizeLayoutMode,
    parseCaptureIndicator,
    parseCutoutGeometry,
    parseDtCutout,
    parsePanelGeometry,
    parsePreferredPanelWidth,
    projectCutout,
    projectTopBarInsets,
    readPanelGeometry,
    resolveCornerEdgeTarget,
    splitClockText,
}} from {json.dumps(geom_url)};

const panels = [
    {{raw: '3024 1986 1453 16 118 64 32 32 96', attached: false, scales: [1, 1.5, 2]}},
    {{raw: '3472 2266 1677 16 118 64 32 32 96', attached: false, scales: [1, 2]}},
    {{raw: '2560 1664 1125 0 310 58 0 20 64', attached: true, scales: [1, 1.333333, 2]}},
    {{raw: '2880 1864 1286 0 308 55 0 17 64', attached: true, scales: [1, 1.5, 2]}},
    {{raw: '3024 1964 1328 0 368 63 0 20 74', attached: true, scales: [1, 2]}},
    {{raw: '3456 2234 1544 0 368 63 0 20 74', attached: true, scales: [1, 1.333333, 2]}},
];

for (const p of panels) {{
    const c = parseCutoutGeometry(p.raw);
    assert.ok(c && isValidCutout(c));
    for (const s of p.scales) {{
        const w = Math.round(c.panelWidth / s);
        const hShown = Math.round(c.panelHeight / s);
        const hHidden = Math.round((c.panelHeight - c.notchRows) / s);
        const proj = projectCutout(c, w, hShown, 0);
        assert.ok(proj);
        assert.equal(proj.attached, p.attached);
        assert.equal(projectCutout(c, w, hHidden, 0), null);
        assert.equal(projectCutout(c, w, hShown, 2), null);
        assert.ok(proj.minPanelHeight >= proj.top + proj.height - 1e-6);
        assert.ok(proj.minPanelHeight >= proj.notchHeight - 1e-6);

        const layout = computeSplitLayout({{
            panelWidth: w,
            workAreaOffset: 0,
            cutoutLeft: proj.left,
            cutoutRight: proj.right,
            actorGap: proj.actorGap,
            dateWidth: 58,
            timeWidth: 84,
        }});
        const visDateRight = layout.originX + layout.dateBox.x2 - 3;
        const visTimeLeft = layout.originX + layout.timeBox.x1 + 3;
        assert.ok(visDateRight < proj.left - KERNEL_PRIVACY_MARGIN_PX * proj.scale);
        assert.ok(visTimeLeft > proj.right + KERNEL_PRIVACY_MARGIN_PX * proj.scale);
        assert.ok(visDateRight < proj.left - SHELL_PRIVACY_MARGIN_LOGICAL);
        assert.ok(visTimeLeft > proj.right + SHELL_PRIVACY_MARGIN_LOGICAL);
        const leftGap = proj.left - (layout.originX + layout.dateBox.x2);
        const rightGap = (layout.originX + layout.timeBox.x1) - proj.right;
        assert.ok(Math.abs(leftGap - rightGap) <= 1);
        const arrowX = layout.originX + layout.totalWidth * layout.arrowAlignment;
        assert.ok(Math.abs(arrowX - proj.center) <= 1);
    }}
}}

assert.equal(parseCutoutGeometry('3024 1986 1453 0 118 64 32 32 96'), null);
assert.equal(parseCutoutGeometry('3024 1986 3000 16 118 64 32 32 96'), null);
assert.equal(parseDtCutout(null, null), null);

const nb = new Uint8Array(4);
new DataView(nb.buffer).setUint32(0, 96, false);
const cb = new Uint8Array(32);
const dv = new DataView(cb.buffer);
[3024, 1986, 1453, 16, 118, 64, 32, 32].forEach((v, i) => dv.setUint32(i * 4, v, false));
assert.equal(parseDtCutout(cb, nb).width, 118);

const fb = deriveNotchBandCutout(64, '2560x1664\\n5120x3328\\n');
assert.equal(fb.panelWidth, 2560);
assert.equal(fb.panelHeight, 1664);
assert.equal(fb.width, 320);

const dock = computeSplitLayout({{
    panelWidth: 1280, workAreaOffset: 60,
    cutoutLeft: 562.5, cutoutRight: 717.5, actorGap: 5, dateWidth: 60, timeWidth: 80,
}});
assert.equal(dock.originX + dock.dateBox.x2, 557);
assert.equal(dock.originX + dock.timeBox.x1, 723);

assert.deepEqual(splitClockText('Dec 8\\u2002\\u20073:23 PM', '\\u20073:23 PM'), {{date: 'Dec 8', time: '3:23 PM'}});
assert.deepEqual(splitClockText('Tue Dec 8\\u200215:23:09', '15:23:09'), {{date: 'Tue Dec 8', time: '15:23:09'}});
assert.deepEqual(splitClockText('\\u20073:23 PM', '\\u20073:23 PM'), {{date: '', time: '3:23 PM'}});
assert.deepEqual(splitClockText('15:23\\u2002Dec 8', '15:23'), {{date: 'Dec 8', time: '15:23'}});
assert.deepEqual(splitClockText('Dec 8\\u2002\\u20073:24 PM', '\\u20073:23 PM'), {{date: 'Dec 8', time: '3:24 PM'}});

const pill = parseCutoutGeometry('3024 1986 1453 16 118 64 32 32 96');
assert.equal(projectCutout(pill, 1512, 993, 0).minPanelHeight, 48);
assert.equal(projectCutout(pill, 2016, 1324, 0).minPanelHeight, 64);
assert.equal(projectCutout(pill, 3024, 1986, 0).minPanelHeight, 96);
assert.equal(projectCutout(pill, 1008, 662, 0).minPanelHeight, 32);
assert.equal(projectCutout(pill, 1680, 1104, 0).minPanelHeight, 54);
assert.equal(projectCutout(pill, 2268, 1490, 0).minPanelHeight, 73);
assert.equal(projectCutout(pill, 1738, 1142, 0).minPanelHeight, 56);
assert.equal(projectCutout(pill, 1815, 1191, 0).minPanelHeight, 58);
assert.equal(computePanelHeight(48, 32), 48);
assert.equal(computePanelHeight(32, 32), null);
assert.equal(computePanelHeight(48, 52), null);
assert.equal(computePanelHeight(48.0000000001, 32), 48);
assert.equal(computePanelHeight(0, 32), null);
assert.equal(computePanelHeight(NaN, 32), null);

// Dynamic kernel capture_indicator parsing & keepout across all 3 panel classes:
assert.equal(parseCaptureIndicator('off 0 0 0 0 none\\n'), null);
assert.equal(parseCaptureIndicator('camera 0 0 0 0 dot'), null);
assert.equal(parseCaptureIndicator('bogus 1 2 3 4 dot'), null);
const neoDot = parseCaptureIndicator('camera 1198 26 12 12 dot\\n');
assert.deepEqual(neoDot, {{state: 'camera', x: 1198, y: 26, width: 12, height: 12, style: 'dot'}});
const neoBar = parseCaptureIndicator('both 1044 0 320 3 bar');
assert.equal(neoBar.style, 'bar');

// Basic panel (no cutout): off & top-edge bar keep clock centred; dot opens a gap
assert.equal(computeIndicatorKeepout(null, null, {{scale: 0.5, panelWidth: 1204}}), null);
assert.equal(computeIndicatorKeepout(null, neoBar, {{scale: 0.5, panelWidth: 1204}}), null);
const neoKeep = computeIndicatorKeepout(null, neoDot, {{scale: 0.5, panelWidth: 1204}});
assert.ok(neoKeep);
assert.equal(neoKeep.left, 599);
assert.equal(neoKeep.right, 605);
const neoLayout = computeSplitLayout({{
    panelWidth: 1204, cutoutLeft: neoKeep.left, cutoutRight: neoKeep.right,
    actorGap: neoKeep.actorGap, leftGap: neoKeep.leftGap, rightGap: neoKeep.rightGap,
    dateWidth: 50, timeWidth: 50,
}});
// Visible date right edge stays left of dot (599), visible time left edge stays right of dot (605)
assert.ok(neoLayout.originX + neoLayout.dateBox.x2 - 3 < 599);
assert.ok(neoLayout.originX + neoLayout.timeBox.x1 + 3 > 605);

// PROLED pill + tightened 5 pt kernel dot (visible 14x14 bounds, 1580..1594 native):
// circle runs 790.5..796.5 logical px (5 px right of pill 785.5); hover pill clears AA rim
// (797.0) and time text (actor + 3 border + 6 padding) lands ~1 dot-width (~7.5 px) clear.
const pillProj = projectCutout(pill, 1512, 993, 0);
const pillDot = parseCaptureIndicator('camera 1580 41 14 14 dot');
const pillKeep = computeIndicatorKeepout(pillProj, pillDot, {{scale: 0.5, panelWidth: 1512}});
assert.ok(pillKeep.right > pillProj.right);
const pillDotLayout = computeSplitLayout({{
    panelWidth: 1512, cutoutLeft: pillKeep.left, cutoutRight: pillKeep.right,
    actorGap: pillKeep.actorGap, leftGap: pillKeep.leftGap, rightGap: pillKeep.rightGap,
    dateWidth: 58, timeWidth: 84,
}});
const pillVisTimeLeft = pillDotLayout.originX + pillDotLayout.timeBox.x1 + 3;
const pillTimeTextLeft = pillVisTimeLeft + 6;
assert.ok(pillVisTimeLeft >= 798);
assert.ok(pillTimeTextLeft - 796.5 >= 6 && pillTimeTextLeft - 796.5 <= 8);
// Left side stays anchored to the pill
assert.ok(pillDotLayout.originX + pillDotLayout.dateBox.x2 - 3 < pillProj.left);

// Notch + tightened 5 pt kernel dot (visible 14x14 bounds): right side shifts past dot
const notchCutout = parseCutoutGeometry('2880 1864 1286 0 308 55 0 17 64');
const notchProj = projectCutout(notchCutout, 1440, 932, 0);
const notchDot = parseCaptureIndicator('mic 1603 25 14 14 dot');
const notchKeep = computeIndicatorKeepout(notchProj, notchDot, {{scale: 0.5, panelWidth: 1440}});
const notchDotLayout = computeSplitLayout({{
    panelWidth: 1440, cutoutLeft: notchKeep.left, cutoutRight: notchKeep.right,
    actorGap: notchKeep.actorGap, leftGap: notchKeep.leftGap, rightGap: notchKeep.rightGap,
    dateWidth: 58, timeWidth: 84,
}});
assert.ok(notchDotLayout.originX + notchDotLayout.timeBox.x1 + 3 > (1603 + 14) * 0.5);

assert.equal(normalizeLayoutMode('split'), 'split');
assert.equal(normalizeLayoutMode('right'), 'right');
assert.equal(normalizeLayoutMode(''), 'split');
assert.equal(normalizeLayoutMode('unknown'), 'split');
assert.equal(normalizeLayoutMode(null), 'split');

// Cutout-less panel (2408x1506 native) across fractional & DCP-scaled modes (100-200%):
// capture_indicator is always in native panel pixels, so monitorWidth / nativePanelWidth
// keeps the dot keepout centred even when logicalScale is 1x or 2x on a scaled mode.
assert.equal(parsePreferredPanelWidth('2408x1506\\n4816x3012\\n1928x1204\\n'), 2408);
const dotNative = parseCaptureIndicator('camera 1197 25 14 14 dot');
for (const [mw, rawScale] of [[2408, 1], [1928, 1], [1606, 2], [1384, 2], [1204, 2]]) {{
    const s = computeNativeIndicatorScale({{
        cutoutProj: null, nativePanelWidth: 2408, monitorWidth: mw, logicalScale: rawScale,
    }});
    const keep = computeIndicatorKeepout(null, dotNative, {{scale: s, panelWidth: mw}});
    assert.ok(keep);
    assert.ok(Math.abs(keep.center - mw / 2) <= 1.0, `dot centre off at mw=${{mw}}`);
}}

// Safe-area top-bar corner insets from panel_geometry (linux#6121 + linux#6141):
assert.equal(cornerXInset(0, 0), 0);
assert.equal(cornerXInset(62, 0), 62);
assert.equal(cornerXInset(62, 62), 0);
assert.equal(cornerXInset(62, 96), 0);
assert.equal(cornerXInset(34, 0), 34);
for (const r of [1, 34, 39, 62]) {{
    for (let y = 0; y <= r + 2; y++) {{
        const x = cornerXInset(r, y);
        const clears = (yy, xx) => {{
            if (yy >= r || xx >= r)
                return true;
            const dx = r - xx;
            const dy = r - yy;
            return dx * dx + dy * dy <= r * r;
        }};
        assert.ok(clears(y, x), `r=${{r}} y=${{y}} x=${{x}} must clear corner`);
        if (x > 0)
            assert.ok(!clears(y, x - 1), `r=${{r}} y=${{y}} x=${{x}} must be minimal`);
    }}
}}

const pgProled = parsePanelGeometry([
    'panel_width 3024',
    'panel_height 1986',
    'width_mm 302',
    'height_mm 199',
    'adj_height_mm 189',
    'ppi 254',
    'corner_radius 62 62 62 62',
    'corner_exponent 2000',
    'notch_rows 96',
    'safe_area 62 96 2900 1828',
    'safe_area_top_insets 62 62',
    'safe_area_bottom_insets 62 62',
    'safe_area_top_left 62 0 1391 96',
    'safe_area_top_right 1571 0 1391 96',
    'cutout 1453 16 118 64 32 32 0 0',
    'camera_above_active_area 0',
    'scanout_offset_y 0',
    'future_unknown_field 1 2 3',
].join('\\n'));
assert.ok(pgProled);
assert.deepEqual(pgProled.safeAreaTopInsets, {{left: 62, right: 62}});
assert.deepEqual(projectTopBarInsets(pgProled, 1512, 993, 0), {{left: 31, right: 31}});
assert.deepEqual(projectTopBarInsets(pgProled, 2016, 1324, 0), {{left: 42, right: 42}});
assert.deepEqual(projectTopBarInsets(pgProled, 2268, 1490, 0), {{left: 47, right: 47}});
assert.deepEqual(projectTopBarInsets(pgProled, 3024, 1986, 0), {{left: 62, right: 62}});
// Notch-hidden mode clears top insets even before scanout_offset_y updates
assert.deepEqual(projectTopBarInsets(pgProled, 1512, 945, 0), {{left: 0, right: 0}});
// Rotated or mismatched aspect ratio falls back to zero
assert.deepEqual(projectTopBarInsets(pgProled, 1512, 993, 2), {{left: 0, right: 0}});
assert.deepEqual(projectTopBarInsets(pgProled, 1512, 850, 0), {{left: 0, right: 0}});

const pgProledHidden = parsePanelGeometry(
    'panel_width 3024\\npanel_height 1986\\ncorner_radius 62 62 62 62\\nnotch_rows 96\\nsafe_area_top_insets 0 0\\nscanout_offset_y 96\\n'
);
assert.deepEqual(projectTopBarInsets(pgProledHidden, 1512, 945, 0), {{left: 0, right: 0}});

// Air 13 (34 px top corners, 64 px notch)
const pgAir13 = parsePanelGeometry(
    'panel_width 2560\\npanel_height 1664\\ncorner_radius 34 34 0 0\\nnotch_rows 64\\nsafe_area_top_insets 34 34\\nscanout_offset_y 0\\n'
);
assert.deepEqual(projectTopBarInsets(pgAir13, 1280, 832, 0), {{left: 17, right: 17}});
assert.deepEqual(projectTopBarInsets(pgAir13, 1920, 1248, 0), {{left: 26, right: 26}});
assert.deepEqual(projectTopBarInsets(pgAir13, 1280, 800, 0), {{left: 0, right: 0}});

// Cutout-less rounded panel (2408x1506, 34 px top corners, notch_rows 0)
const pgRoundedBar = parsePanelGeometry(
    'panel_width 2408\\npanel_height 1506\\ncorner_radius 34 34 0 0\\nnotch_rows 0\\nsafe_area_top_insets 34 34\\ncamera_above_active_area 1\\nscanout_offset_y 0\\n'
);
assert.deepEqual(projectTopBarInsets(pgRoundedBar, 1204, 753, 0), {{left: 17, right: 17}});
assert.deepEqual(projectTopBarInsets(pgRoundedBar, 1606, 1004, 0), {{left: 23, right: 23}});
assert.deepEqual(projectTopBarInsets(pgRoundedBar, 1928, 1204, 0), {{left: 28, right: 28}});
assert.deepEqual(projectTopBarInsets(pgRoundedBar, 2408, 1506, 0), {{left: 34, right: 34}});

// Older linux#6121 panel_geometry without safe_area_top_insets derives from corner_radius
const pg6121 = parsePanelGeometry(
    'panel_width 3456\\npanel_height 2234\\ncorner_radius 39 39 0 0\\nnotch_rows 74\\nscanout_offset_y 0\\n'
);
assert.equal(pg6121.safeAreaTopInsets, null);
assert.deepEqual(projectTopBarInsets(pg6121, 1728, 1117, 0), {{left: 20, right: 20}});
assert.deepEqual(projectTopBarInsets(pg6121, 1728, 1080, 0), {{left: 0, right: 0}});

// Sharp display and absent ABI fall back to zero padding
const pgSharp = parsePanelGeometry(
    'panel_width 2560\\npanel_height 1600\\ncorner_radius 0 0 0 0\\nnotch_rows 0\\nsafe_area_top_insets 0 0\\nscanout_offset_y 0\\n'
);
assert.deepEqual(projectTopBarInsets(pgSharp, 1280, 800, 0), {{left: 0, right: 0}});

// With the real bar height the inset is concentric: the pill's round end keeps
// GNOME's own top margin from the corner arc, neither cut off nor over-padded.
// [geometry, bar height in native px at 200%]
for (const [pg, bar200] of [[pgProled, 96], [pg6121, 74], [pgAir13, 64], [pgRoundedBar, 64]]) {{
    const R = pg.cornerRadius.topRight;
    for (const uiScale of [1, 4 / 3, 1.5, 5 / 3, 2]) {{
        const mw = Math.round(pg.panelWidth / uiScale);
        const mh = Math.round(pg.panelHeight / uiScale);
        const scale = mw / pg.panelWidth;
        const bar = pg.notchRows ? Math.ceil(bar200 * scale) : 32;
        const {{left, right}} = projectTopBarInsets(pg, mw, mh, 0, bar);
        assert.equal(left, right);
        const margin = 3 / scale;
        const half = bar / 2 / scale;
        const cap = half - margin;
        const cx = right / scale + half;
        const gap = cx >= R
            ? margin
            : R - Math.hypot(R - cx, Math.max(0, R - half)) - cap;
        assert.ok(gap >= margin - 1e-6, `R=${{R}} ui=${{uiScale}} gap=${{gap}}`);
        assert.ok(right / scale <= Math.max(0, R - half) + 1 + 1 / scale,
            `R=${{R}} ui=${{uiScale}} over-padded by ${{right}}`);
    }}
}}
assert.deepEqual(projectTopBarInsets(pgProled, 1512, 993, 0, 48), {{left: 7, right: 7}});
assert.deepEqual(projectTopBarInsets(pg6121, 1728, 1117, 0, 37), {{left: 1, right: 1}});
assert.deepEqual(projectTopBarInsets(pgAir13, 1280, 832, 0, 32), {{left: 1, right: 1}});
assert.deepEqual(projectTopBarInsets(pgRoundedBar, 1204, 753, 0, 32), {{left: 1, right: 1}});
assert.deepEqual(projectTopBarInsets(pgProled, 1512, 993, 0, 200), {{left: 0, right: 0}});
assert.deepEqual(projectTopBarInsets(pgProled, 1512, 945, 0, 32), {{left: 0, right: 0}});
assert.deepEqual(projectTopBarInsets(pgProled, 1512, 993, 0, NaN), {{left: 31, right: 31}});
assert.deepEqual(projectTopBarInsets(
    {{...pgProled, cornerRadius: null}}, 1512, 993, 0, 48), {{left: 7, right: 7}});
assert.deepEqual(projectTopBarInsets(null, 1280, 800, 0), {{left: 0, right: 0}});
assert.equal(parsePanelGeometry('panel_width 0\\npanel_height 1000\\n'), null);
assert.equal(parsePanelGeometry('panel_width 1000\\npanel_height 1000\\nsafe_area_top_insets 600 500\\n'), null);

// readPanelGeometry mock-Gio check (unique match, absent, ambiguous duplicate)
const makeMockGio = (entries) => ({{
    FileQueryInfoFlags: {{NONE: 0}},
    IOErrorEnum: {{NOT_FOUND: 1}},
    File: {{
        new_for_path: () => ({{
            enumerate_children: () => {{
                let idx = 0;
                const names = Object.keys(entries);
                return {{
                    next_file: () => (idx < names.length ? {{get_name: () => names[idx++]}} : null),
                    close: () => {{}},
                }};
            }},
            get_child: (dirName) => ({{
                get_child: (childName) => ({{
                    query_exists: () => childName === 'panel_geometry' && entries[dirName] !== null,
                    load_contents: () => [true, new TextEncoder().encode(entries[dirName])],
                }}),
            }}),
        }}),
    }},
}});
const readOk = readPanelGeometry(makeMockGio({{
    'card0-DP-1': null,
    'card1-eDP-1': 'panel_width 3024\\npanel_height 1986\\nsafe_area_top_insets 62 62\\n',
}}), 'eDP-1');
assert.deepEqual(readOk?.safeAreaTopInsets, {{left: 62, right: 62}});
assert.equal(readPanelGeometry(makeMockGio({{'card1-eDP-1': null}}), 'eDP-1'), null);
assert.equal(readPanelGeometry(makeMockGio({{
    'card0-eDP-1': 'panel_width 3024\\npanel_height 1986\\nsafe_area_top_insets 62 62\\n',
    'card1-eDP-1': 'panel_width 2560\\npanel_height 1664\\nsafe_area_top_insets 34 34\\n',
}}), 'eDP-1'), null);

// Outer corner click-target hit resolution without moving items:
assert.equal(resolveCornerEdgeTarget({{
    x: 0, panelX: 0, panelWidth: 1512, leftInset: 4, rightInset: 4, leftEdge: 8, rightEdge: 1504,
}}), 'left');
assert.equal(resolveCornerEdgeTarget({{
    x: 7.9, panelX: 0, panelWidth: 1512, leftInset: 4, rightInset: 4, leftEdge: 8, rightEdge: 1504,
}}), 'left');
assert.equal(resolveCornerEdgeTarget({{
    x: 8, panelX: 0, panelWidth: 1512, leftInset: 4, rightInset: 4, leftEdge: 8, rightEdge: 1504,
}}), null);
assert.equal(resolveCornerEdgeTarget({{
    x: 756, panelX: 0, panelWidth: 1512, leftInset: 4, rightInset: 4, leftEdge: 8, rightEdge: 1504,
}}), null);
assert.equal(resolveCornerEdgeTarget({{
    x: 1503.9, panelX: 0, panelWidth: 1512, leftInset: 4, rightInset: 4, leftEdge: 8, rightEdge: 1504,
}}), null);
assert.equal(resolveCornerEdgeTarget({{
    x: 1504, panelX: 0, panelWidth: 1512, leftInset: 4, rightInset: 4, leftEdge: 8, rightEdge: 1504,
}}), 'right');
assert.equal(resolveCornerEdgeTarget({{
    x: 1511.9, panelX: 0, panelWidth: 1512, leftInset: 4, rightInset: 4, leftEdge: 8, rightEdge: 1504,
}}), 'right');
assert.equal(resolveCornerEdgeTarget({{
    x: 1512, panelX: 0, panelWidth: 1512, leftInset: 4, rightInset: 4, leftEdge: 8, rightEdge: 1504,
}}), 'right');
assert.equal(resolveCornerEdgeTarget({{
    x: 1512.1, panelX: 0, panelWidth: 1512, leftInset: 4, rightInset: 4, leftEdge: 8, rightEdge: 1504,
}}), null);
assert.equal(resolveCornerEdgeTarget({{
    x: -0.1, panelX: 0, panelWidth: 1512, leftInset: 4, rightInset: 4, leftEdge: 8, rightEdge: 1504,
}}), null);
// No insets active -> never intercept edge clicks
assert.equal(resolveCornerEdgeTarget({{
    x: 0, panelX: 0, panelWidth: 1512, leftInset: 0, rightInset: 0, leftEdge: 8, rightEdge: 1504,
}}), null);
assert.equal(resolveCornerEdgeTarget({{
    x: 1511, panelX: 0, panelWidth: 1512, leftInset: 0, rightInset: 0, leftEdge: 8, rightEdge: 1504,
}}), null);
// Non-zero panelX (secondary monitor offset) and asymmetric/missing target edges
assert.equal(resolveCornerEdgeTarget({{
    x: 1920, panelX: 1920, panelWidth: 1512, leftInset: 4, rightInset: 0, leftEdge: 1928, rightEdge: null,
}}), 'left');
assert.equal(resolveCornerEdgeTarget({{
    x: 3431, panelX: 1920, panelWidth: 1512, leftInset: 0, rightInset: 4, leftEdge: null, rightEdge: 3424,
}}), 'right');
assert.equal(resolveCornerEdgeTarget({{
    x: 0, panelX: 0, panelWidth: 1512, leftInset: 4, rightInset: 4, leftEdge: 0, rightEdge: 1512,
}}), null);
assert.equal(resolveCornerEdgeTarget({{
    x: 0, panelX: 0, panelWidth: 0, leftInset: 4, rightInset: 4, leftEdge: 8, rightEdge: 1504,
}}), null);
"""
            test_file = Path(tmp) / 'run.mjs'
            test_file.write_text(script)
            res = subprocess.run([node, str(test_file)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_existing_user_enable_helper(self):
        helper = PKG / 'aurora-gnome-topbar-enable'
        self.assertTrue(helper.is_file())
        unit = (PKG / 'aurora-gnome-topbar-enable.service').read_text()
        self.assertIn('org.gnome.Shell@user.service', unit)
        self.assertIn('org.gnome.Shell@gdm.service', unit)
        self.assertIn('ConditionPathExists=!%E/aurora-topbar-enabled', unit)

        gdm_dconf = (PKG / '60-aurora-topbar-gdm.dconf').read_text()
        self.assertIn('[org/gnome/shell]', gdm_dconf)
        self.assertIn('disable-user-extensions=false', gdm_dconf)
        self.assertIn("enabled-extensions=['aurora-topbar@aurorasilicon.org']", gdm_dconf)

        gdm_locks = (PKG / '60-aurora-topbar-gdm.locks').read_text()
        self.assertIn('/org/gnome/shell/disable-user-extensions', gdm_locks)
        self.assertIn('/org/gnome/shell/enabled-extensions', gdm_locks)

        spec = (PKG / 'aurora-platform.spec').read_text()
        self.assertIn('/dconf/db/gdm.d/60-aurora-topbar', spec)
        self.assertIn('/dconf/db/gdm.d/locks/60-aurora-topbar', spec)
        self.assertIn('%post -n aurora-gnome-topbar', spec)
        self.assertIn('%postun -n aurora-gnome-topbar', spec)
        self.assertIn('dconf update', spec)

        def run_case(enabled_init: str, disabled_init: str, pre_stamp: bool = False,
                     disable_user_ext: str = 'false'):
            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                cfg = tmp_path / 'config'
                bin_dir = tmp_path / 'bin'
                state = tmp_path / 'state.json'
                bin_dir.mkdir()
                state.write_text(json.dumps({
                    'enabled-extensions': enabled_init,
                    'disabled-extensions': disabled_init,
                    'disable-user-extensions': disable_user_ext,
                    'sets': [],
                }))
                fake_gs = bin_dir / 'gsettings'
                fake_gs.write_text(
                    '#!/usr/bin/python3\n'
                    'import json, os, sys\n'
                    'p = os.environ["FAKE_GS_STATE"]\n'
                    'd = json.load(open(p))\n'
                    'if sys.argv[1] == "get":\n'
                    '    print(d[sys.argv[3]])\n'
                    'elif sys.argv[1] == "set":\n'
                    '    d[sys.argv[3]] = sys.argv[4]\n'
                    '    d["sets"].append([sys.argv[3], sys.argv[4]])\n'
                    '    json.dump(d, open(p, "w"))\n'
                )
                fake_gs.chmod(0o755)
                if pre_stamp:
                    cfg.mkdir(parents=True)
                    (cfg / 'aurora-topbar-enabled').write_text('1\n')
                env = {
                    **os.environ,
                    'PATH': f'{bin_dir}:{os.environ.get("PATH", "")}',
                    'XDG_CONFIG_HOME': str(cfg),
                    'FAKE_GS_STATE': str(state),
                }
                res = subprocess.run([sys.executable, str(helper)], env=env, capture_output=True, text=True)
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                return json.loads(state.read_text()), (cfg / 'aurora-topbar-enabled').exists()

        # 1. Existing user with @as [] -> enables extension & writes stamp
        st, stamped = run_case('@as []', '@as []')
        self.assertTrue(stamped)
        self.assertEqual(st['sets'], [['enabled-extensions', "['aurora-topbar@aurorasilicon.org']"]])

        # 2. Existing user with another extension -> preserves it & appends
        st, stamped = run_case("['other@example.com']", '@as []')
        self.assertTrue(stamped)
        self.assertEqual(st['sets'], [['enabled-extensions', "['other@example.com', 'aurora-topbar@aurorasilicon.org']"]])

        # 3. User explicitly disabled it -> respects opt-out & writes stamp
        st, stamped = run_case('@as []', "['aurora-topbar@aurorasilicon.org']")
        self.assertTrue(stamped)
        self.assertEqual(st['sets'], [])

        # 4. Stamp already exists (user disabled later) -> no-op
        st, stamped = run_case('@as []', '@as []', pre_stamp=True, disable_user_ext='true')
        self.assertTrue(stamped)
        self.assertEqual(st['sets'], [])

        # 5. Upgraded user with disable-user-extensions=true (from prior shell
        # crash) and no opt-out -> clears disable-user-extensions once + enables
        st, stamped = run_case('@as []', '@as []', disable_user_ext='true')
        self.assertTrue(stamped)
        self.assertEqual(st['sets'], [
            ['disable-user-extensions', 'false'],
            ['enabled-extensions', "['aurora-topbar@aurorasilicon.org']"],
        ])

        # 6. User explicitly opted out while disable-user-extensions=true -> leaves both alone
        st, stamped = run_case('@as []', "['aurora-topbar@aurorasilicon.org']", disable_user_ext='true')
        self.assertTrue(stamped)
        self.assertEqual(st['sets'], [])


if __name__ == '__main__':
    unittest.main()
