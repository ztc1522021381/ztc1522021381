# -*- coding: utf-8 -*-
"""重建路演 PPT：第 1-4、6-12 页沿用原页面图；第 5 页改为「我要讲哪些」，保留截图。"""
import copy
from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.oxml.ns import qn

PAGES = r"E:\Desktop\wanxin-report-clean\_deck_work\pages"
ASSETS = r"E:\Desktop\wanxin-report-clean\_deck_work\build"
OUT = r"E:\Desktop\路演PPT_v2_万新电器.pptx"  # placeholder, replaced in __main__
OUT = r"E:\Desktop\路演PPT_v2_万新电气生产运营报表智能体.pptx"

SRC_PAGES = [
    "p01_0_X4.jpg", "p02_0_X8.jpg", "p03_0_X11.jpg", "p04_0_X14.jpg",
    None,  # 第 5 页重做
    "p06_0_X20.jpg", "p07_0_X23.jpg", "p08_0_X26.jpg", "p09_0_X29.jpg",
    "p10_0_X32.jpg", "p11_0_X35.jpg",
]

FONT = "Noto Sans SC"
INK = RGBColor(0x1F, 0x29, 0x37)
INK_TITLE = RGBColor(0x16, 0x16, 0x16)
GREY = RGBColor(0x52, 0x5A, 0x60)
GREY_SOFT = RGBColor(0x6B, 0x76, 0x84)
FOOT_GREY = RGBColor(0x83, 0x8A, 0x8F)
BLUE = RGBColor(0x10, 0x5D, 0xA3)
BLUE_SOFT = RGBColor(0x2C, 0x6C, 0xA8)
CARD_BORDER = RGBColor(0xE1, 0xE9, 0xF0)
CHIP_BG = RGBColor(0xE7, 0xF1, 0xFA)
CALLOUT_BORDER = RGBColor(0xBF, 0xD9, 0xF2)

SW, SH = 13.333, 7.5

NOTES = {
1: ("第 1 页　封面（约 0:15）",
    "各位评委好，我们是 Xstar 队，作品是万新电气生产运营报表智能体。填报员说一句话就能补报日报，主管审核签发，"
    "管理人员看到的是数字冻结、可以回查的正式版。"),
2: ("第 2 页　每周例会前，主管要从三个系统里凑出一份周报（约 0:20）",
    "先看业务现状。数据分在 ERP、MES、OA 三处，每周例会前，主管要从三个系统查数、核对，才能编出周报；"
    "有产线补报，要等审核完再重算；到月底，再按自然月做一遍。"),
3: ("第 3 页　企业把 AI 用在报表上，最在意这四件事（约 0:35）",
    "企业把 AI 用到报表上，最在意四件事，我们是按工业现场对安全和稳定的要求来做的。第一，数字准不准：数字全部由系统计算，"
    "模型不碰数。第二，数据安不安全：本机运行，可以完全不外连，权限在模型之前生效。第三，出了问题能不能追：每一步都有办理记录，"
    "正式版带版本号冻结。第四，稳不稳、好不好用：断网、没有密钥照常运行，一句话补报，解压后双击就能跑。"),
4: ("第 4 页　一条链路走完：接入、补报、审核、签发、回查（约 0:20）",
    "方案是一条链路走到底，共五步：三份表接入清洗，填报员对话补报，主管审核，主管签发正式版，管理人员回查。"
    "形态是本机服务加浏览器工作台，解压后双击启动，不装 Python，不联网也能跑。"),
5: ("第 5 页　同一次运行走完主线（约 0:30）",
    "这是实际运行的主线，完整过程在提交的录屏里。A 线填报员说：12 月 2 日计划 100 件、完工 90 件、合格 80 件。"
    "系统发现缺检验量，追问，补上 86，确认提交。同一个身份去要 B 线日报，被拦截，不产生任何记录。主管审核通过，"
    "签发本周周报，得到正式版 v1。管理人员回查，数字和签发时一致。\n"
    "【讲法】按「补报 → 越权 → 审核 → 签发 → 回查」这五件事讲，不按录屏时间点讲；屏幕上的五条就是提词，"
    "念完五条正好 30 秒。列完五条补一句：完整过程在提交的录屏里，问答环节可以现场再做一遍。"),
6: ("第 6 页　每句话固定走七步，每一步都能展开看（约 0:35）",
    "先说安全和可控，也就是题面说的 Harness。用户的每一句话都固定走七步：核对身份、检查可疑指令、弄清要办什么、"
    "系统计算或查制度、按权限筛选、组织回答、记入审计。只有第三步和第六步可能用到模型。另有三条硬约束："
    "写操作先预览、再二次确认；话里自称主管不改变身份；无权看的内容在组织回答之前就被筛掉，不进模型上下文。"),
7: ("第 7 页　模型只做两件事，数字一个都不让它算（约 0:25）",
    "再说数字可信。我们的原则是：模型只做两件事，数字一个都不让它算。一是规则没认出的说法，由模型判断要办什么；"
    "二是把系统算好的结果说通顺。回答里的每个数字都要和计算结果比对，对不上就改用模板。所以没有密钥、断网，全流程照样走通。"),
8: ("第 8 页　补报一条，周报跟着变；签发之后，正式版不再变（约 0:30）",
    "看结果，这一周的周报，两线合计。补报审核前，完工 4,719 件，已通过 8 份。补报审核通过后自动计入：完工 4,809 件，"
    "已通过 9 份，计划完成率 96.86%，检验合格率 97.98%。还有一条没通过审核，报表就标「部分数据」，不把缺口藏起来。"
    "签发后正式版 v1 的数字冻结，之后只有预览会变。"),
9: ("第 9 页　追问口径时，回答带算式、带条款、带数据范围（约 0:15）",
    "追问口径时，比如问 11 月月报的计划完成率怎么算，回答里有算式，有条款出处，有数据范围。停用的旧版制度不参与检索。"),
10: ("第 10 页　越权不生效，每一步办理都留痕（约 0:25）",
    "再说可追溯。一个操作能不能做，系统同时看流程路由、登录身份、对象状态。填报员只管本线，主管审核签发，"
    "管理人员只看正式版。越权请求只得到一句说明，数据不变。办理记录只增不改，谁在什么时候办了什么，都查得到。"),
11: ("第 11 页　数字经得起重算，装到电脑上就能用（约 0:30）",
    "最后说稳定和落地。数字我们不经过程序，直接从素材表重算，和系统输出全部一致，260 项自动测试通过。"
    "模型不可用时自动降级，审计写不进去就中止操作，数据定时备份、可以恢复。交付包自带运行环境，Windows 11 实机走通。"
    "限制也如实说：数据库是 SQLite，适合试点规模；趋势图没有做。"),
}

# 第 5 页：我要讲的 5 件事
POINTS = [
    ("补报", "：一句话录入，只追问缺的那一项",
     "A 线说「12 月 2 日计划 100、完工 90、合格 80」→ 追问检验量、补 86 → 日报 WX-A-20261202 已提交待审"),
    ("越权", "：同一身份索要 B 线日报，当场拦下",
     "停在第 3 步，不产生办理记录，业务数据一点没变"),
    ("审核", "：主管逐条通过并锁定",
     "已提交待审 → 审核通过并锁定，办理记录 OA-20261212-0002"),
    ("签发", "：先预览、再签发正式版",
     "RPT-W-20261130-ALL-v1，计划完成率 96.86%、检验合格率 97.98%"),
    ("回查", "：管理人员只看已签发版本",
     "数字与签发那一刻一致；日报明细、未签发预览一律看不到"),
]


def add_notes(slide, title, body):
    tf = slide.notes_slide.notes_text_frame
    tf.clear()
    p = tf.paragraphs[0]
    r = p.add_run()
    r.text = title
    r.font.size = Pt(12)
    r.font.bold = True
    r.font.name = FONT
    for line in body.split("\n"):
        p2 = tf.add_paragraph()
        r2 = p2.add_run()
        r2.text = line
        r2.font.size = Pt(11)
        r2.font.name = FONT


def textbox(slide, x, y, w, h, align=PP_ALIGN.LEFT):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = 0
    tf.margin_right = 0
    tf.margin_top = 0
    tf.margin_bottom = 0
    tf.vertical_anchor = MSO_ANCHOR.TOP
    tf.paragraphs[0].alignment = align
    return tb


def style_run(run, size, color, bold=False, spacing=None):
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = color
    run.font.name = FONT
    # 中文字体另设，避免 fallback
    rPr = run._r.get_or_add_rPr()
    for tag in ("a:latin", "a:ea", "a:cs"):
        el = rPr.find(qn(tag))
        if el is None:
            el = rPr.makeelement(qn(tag), {})
            rPr.append(el)
        el.set("typeface", FONT)
    if spacing is not None:
        rPr.set("spc", str(int(spacing * 100)))


def rounded(slide, x, y, w, h, fill=None, line=None, radius=0.06, line_w=1.0, shadow=None):
    shp = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    shp.adjustments[0] = radius
    if fill is None:
        shp.fill.background()
    else:
        shp.fill.solid()
        shp.fill.fore_color.rgb = fill
    if line is None:
        shp.line.fill.background()
    else:
        shp.line.color.rgb = line
        shp.line.width = Pt(line_w)
    shp.shadow.inherit = False
    shp.text_frame.word_wrap = True
    if shadow is not None:
        add_soft_shadow(shp, **shadow)
    return shp


def add_soft_shadow(shape, blur=14, dist=3, alpha=13):
    """加一层柔和外阴影，贴近原页面卡片的浮起感。"""
    spPr = shape._element.spPr
    for old in spPr.findall(qn("a:effectLst")):
        spPr.remove(old)
    xml = (
        '<a:effectLst xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        f'<a:outerShdw blurRad="{int(blur * 12700)}" dist="{int(dist * 12700)}" dir="5400000" '
        'algn="ctr" rotWithShape="0">'
        f'<a:srgbClr val="123A5E"><a:alpha val="{int(alpha * 1000)}"/></a:srgbClr>'
        "</a:outerShdw></a:effectLst>"
    )
    from lxml import etree
    spPr.append(etree.fromstring(xml))


def build_slide5(prs):
    s = prs.slides.add_slide(prs.slide_layouts[6])

    # 背景：从原页面拟合出的渐变
    s.shapes.add_picture(f"{ASSETS}\\bg.png", 0, 0, Inches(SW), Inches(SH))

    # 标题（对齐原页面：字形左 124px、上 115px，28pt）
    tb = textbox(s, 0.59, 0.535, 10.4, 0.62)
    r = tb.text_frame.paragraphs[0].add_run()
    r.text = "同一次运行走完主线：补报、审核、签发、回查"
    style_run(r, 28, INK_TITLE, bold=True)

    # 副标题
    tb = textbox(s, 0.59, 1.18, 10.4, 0.32)
    r = tb.text_frame.paragraphs[0].add_run()
    r.text = "左边按我讲的内容顺序列五件事；右边是补报成功后系统回写的编号、状态和办理记录"
    style_run(r, 13, GREY)

    # 右上角标签（与第 4、6 页一致：浅底蓝字）
    badge = rounded(s, 11.05, 0.60, 1.75, 0.31, fill=RGBColor(0xEA, 0xF5, 0xFC),
                    line=RGBColor(0xC9, 0xDF, 0xF2), radius=0.5)
    badge.text_frame.vertical_anchor = MSO_ANCHOR.MIDDLE
    badge.text_frame.margin_top = 0
    badge.text_frame.margin_bottom = 0
    p = badge.text_frame.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    r = p.add_run()
    r.text = "回应：稳定好落地"
    style_run(r, 12, BLUE, bold=False)

    # 左侧卡片
    rounded(s, 0.60, 1.74, 7.30, 4.42, fill=RGBColor(0xFF, 0xFF, 0xFF), line=CARD_BORDER, radius=0.02,
            shadow=dict(blur=16, dist=3, alpha=9))

    tb = textbox(s, 0.86, 1.90, 6.4, 0.30)
    r = tb.text_frame.paragraphs[0].add_run()
    r.text = "这一页我要讲的 5 件事"
    style_run(r, 13.5, BLUE, bold=True)

    div = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.86), Inches(2.21), Inches(6.78), Emu(9525))
    div.fill.solid()
    div.fill.fore_color.rgb = CARD_BORDER
    div.line.fill.background()
    div.shadow.inherit = False

    row_tops = [2.34, 3.20, 3.95, 4.70, 5.45]
    for i, (lead, rest, detail) in enumerate(POINTS, 1):
        y = row_tops[i - 1]
        dot = s.shapes.add_shape(MSO_SHAPE.OVAL, Inches(0.86), Inches(y + 0.02), Inches(0.26), Inches(0.26))
        dot.fill.solid()
        dot.fill.fore_color.rgb = CHIP_BG
        dot.line.fill.background()
        dot.shadow.inherit = False
        dp = dot.text_frame.paragraphs[0]
        dp.alignment = PP_ALIGN.CENTER
        dot.text_frame.margin_top = 0
        dot.text_frame.margin_bottom = 0
        dr = dp.add_run()
        dr.text = str(i)
        style_run(dr, 10, BLUE_SOFT, bold=True)

        tb = textbox(s, 1.24, y, 6.20, 0.26)
        para = tb.text_frame.paragraphs[0]
        r1 = para.add_run()
        r1.text = lead
        style_run(r1, 13, BLUE, bold=True)
        r2 = para.add_run()
        r2.text = rest
        style_run(r2, 13, INK, bold=True)

        tb = textbox(s, 1.24, y + 0.27, 6.24, 0.42)
        r = tb.text_frame.paragraphs[0].add_run()
        r.text = detail
        style_run(r, 10.5, GREY_SOFT)
        tb.text_frame.paragraphs[0].line_spacing = 1.15
    # 右侧截图（卡面 1644..2525 / 360..1141 → 8.22in / 1.80in，4.405 x 3.905）
    pic = s.shapes.add_picture(f"{ASSETS}\\shot.png", Inches(8.22), Inches(1.80), Inches(4.405), Inches(3.905))
    add_soft_shadow(pic)

    # 右下提示条
    callout = rounded(s, 8.22, 6.18, 4.405, 0.62, fill=RGBColor(0xFF, 0xFF, 0xFF), line=CALLOUT_BORDER,
                      radius=0.17, shadow=dict(blur=16, dist=3, alpha=9))
    p = callout.text_frame.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    r = p.add_run()
    r.text = "完整过程在提交的录屏里；问答环节可以现场操作"
    style_run(r, 11.5, BLUE, bold=True)

    # 页脚
    tb = textbox(s, 0.60, 7.03, 6.0, 0.24)
    r = tb.text_frame.paragraphs[0].add_run()
    r.text = "万新电气 · 生产运营报表智能体"
    style_run(r, 10, FOOT_GREY)

    tb = textbox(s, 12.10, 7.03, 0.65, 0.24, align=PP_ALIGN.RIGHT)
    r = tb.text_frame.paragraphs[0].add_run()
    r.text = "5"
    style_run(r, 10, FOOT_GREY)
    return s


def main():
    prs = Presentation()
    prs.slide_width = Inches(SW)
    prs.slide_height = Inches(SH)

    for idx, name in enumerate(SRC_PAGES, 1):
        if idx == 5:
            slide = build_slide5(prs)
        else:
            slide = prs.slides.add_slide(prs.slide_layouts[6])
            slide.shapes.add_picture(f"{PAGES}\\{name}", 0, 0, Inches(SW), Inches(SH))
        add_notes(slide, *NOTES[idx])

    prs.save(OUT)
    print("saved", OUT)


if __name__ == "__main__":
    main()

