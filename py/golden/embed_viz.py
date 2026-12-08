import base64
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOC = ROOT.parent / "达芬奇Pro_一周实验设计_矫正拼接与3A_.html"
VIZ = ROOT / "data" / "viz"


def data_uri(name):
    b = base64.b64encode((VIZ / name).read_bytes()).decode("ascii")
    return f"data:image/png;base64,{b}"


def img_tag(name):
    return (
        f'<img alt="{name}" src="{data_uri(name)}" '
        'style="width:100%;height:auto;border:1px solid var(--gray-200);border-radius:10px;margin:8px 0">'
    )


def main():
    snippet = f"""<!-- VIZ_START -->
<h3>4.7 逐级可视化：从 GT 大图到拼接输出（C07）</h3>
<p>下面三张图由 <code>py/golden/viz.py</code> 生成，数据与 <code>py/data/reports/metrics.csv</code> 一致。C07 为"全链 + 跨缝合成目标"用例：左路 512×256、右路 512×256、重叠 64 列，输出 960×256；全尺寸时对应 4×4=16 路、单路 4096²、重叠约 128 列、输出 16384²。</p>
<figure>{img_tag("C07_stages.png")}</figure>
<p class="small">图 4-1 C07 全链逐级：GT → 双路退化（坏点/列 FPN/渐晕/噪声/位移/路间光度）→ 坏点、列 NUC、渐晕、反位移、光度对齐 → 羽化拼接。标题中的指标为掩膜后口径：PSNR 61.2 dB、max|Δ| 1687、接缝残差 16.5 DN、跨缝峰值保持 0.976。</p>
<figure>{img_tag("C07_zoom_profiles.png")}</figure>
<p class="small">图 4-2 坏点 64×64 放大（校正前/后）与列均值剖面：列 FPN 被列 NUC 压平；右下图是最终输出相对 GT 的误差图（放大显示）。</p>
<figure>{img_tag("testset_overview.png")}</figure>
<p class="small">图 4-3 最小评测集 C01–C10（每例左路 512×256；右路同源、重叠 64 列）。C01 直通、C02 坏点、C03 列 FPN、C04 渐晕、C05 整像素平移、C06 路间光度、C07 全链+目标、C08 纹理全链、C09 半像素、C10 平整场全链。</p>
<!-- VIZ_END -->"""

    html = DOC.read_text(encoding="utf-8")
    html = re.sub(r"<!-- VIZ_START -->.*?<!-- VIZ_END -->", "", html, flags=re.S)
    anchor = '<section id="onboard">'
    if anchor not in html:
        raise SystemExit("anchor not found")
    html = html.replace(anchor, snippet + "\n\n" + anchor, 1)
    DOC.write_text(html, encoding="utf-8")
    print("updated", DOC, "size", DOC.stat().st_size)


if __name__ == "__main__":
    main()
