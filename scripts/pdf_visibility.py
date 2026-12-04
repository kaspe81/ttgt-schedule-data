"""Preserve the text layer while respecting rectangular PDF clipping paths."""
from pdfminer.pdfinterp import PDFPageInterpreter
from pdfminer.utils import apply_matrix_pt
from pdfplumber.page import PDFPageAggregatorWithMarkedContent


class UnsupportedTextClipping(ValueError):
    pass


class ClippedTextInterpreter(PDFPageInterpreter):
    inherited_clips = ()

    def init_state(self, ctm):
        super().init_state(ctm)
        self.clips = self.inherited_clips
        self.saved_clips = []

    def subinterp(self):
        interpreter = super().subinterp()
        interpreter.inherited_clips = self.clips
        return interpreter

    def do_q(self):
        super().do_q()
        self.saved_clips.append(self.clips)

    def do_Q(self):
        super().do_Q()
        if self.saved_clips:
            self.clips = self.saved_clips.pop()

    def do_W(self):
        # PDF producers draw a clip before showing a row's text, even when some
        # of its glyphs extend into the next row. Retain the actual clip owner.
        path = self.curpath
        if [segment[0] for segment in path] not in (
            ['m', 'l', 'l', 'l', 'h'], ['m', 'l', 'l', 'l', 'l', 'h'],
        ):
            self.clips += (None,)
            return
        points = {apply_matrix_pt(self.ctm, segment[1:]) for segment in path[:-1]}
        xs, ys = sorted({x for x, _ in points}), sorted({y for _, y in points})
        rect = (xs[0], ys[0], xs[1], ys[1]) if len(points) == 4 and len(xs) == len(ys) == 2 else None
        self.clips += (rect,)

    do_W_a = do_W

    def do_TJ(self, seq):
        self.device.clips = self.clips
        super().do_TJ(seq)


class VisibleTextAggregator(PDFPageAggregatorWithMarkedContent):
    clips = ()

    def render_string(self, textstate, seq, ncs, graphicstate):
        self.visible = textstate.render not in (3, 7)
        if self.visible and None in self.clips:
            raise UnsupportedTextClipping('unsupported_text_clip')
        super().render_string(textstate, seq, ncs, graphicstate)

    def render_char(self, *args, **kwargs):
        advance = super().render_char(*args, **kwargs)
        char = self.cur_item._objs[-1]
        # An LTChar box includes font padding. A sliver of its box at the
        # clip boundary does not make the glyph part of the visible text.
        x0, y0, x1, y1 = char.bbox
        for left, bottom, right, top in self.clips if self.visible else ():
            x0, y0, x1, y1 = max(x0, left), max(y0, bottom), min(x1, right), min(y1, top)
        if not self.visible or (
            self.clips and (x1 - x0 <= char.width / 2 or y1 - y0 <= char.height / 2)
        ):
            self.cur_item._objs.pop()
        return advance


def apply_visible_layout(page):
    device = VisibleTextAggregator(page.pdf.rsrcmgr, pageno=page.page_number, laparams=page.pdf.laparams)
    ClippedTextInterpreter(page.pdf.rsrcmgr, device).process_page(page.page_obj)
    page._layout = device.get_result()
