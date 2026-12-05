"""Shared controls and colours for the Windows desktop interface."""
import math
import tkinter as tk
from tkinter import ttk

BG, MUTED = '#ffffff', '#687384'
SIDE, BLUE, INK = '#f1f4f9', '#086bdc', '#192332'
SELECTED, HOVER, LINE = '#e2efff', '#e6edf6', '#e3e9f1'
ROW_ALT = '#f8faff'
ERROR_BG, ERROR_INK = '#fff2f2', '#9e3439'
FONT = 'Microsoft YaHei UI'
BUTTON_INK = '#000000'
BUTTON_FONT = (FONT, 9)
DISABLED_FILL, DISABLED_LINE = '#f8f9fb', '#dce2eb'


def configure_theme(root, px):
    style = ttk.Style(root)
    style.theme_use('clam')
    style.configure('.', font=BUTTON_FONT, background=BG, foreground=INK)
    style.configure('Muted.TLabel', foreground=MUTED)
    style.configure('Error.TFrame', background=ERROR_BG)
    style.configure('Error.TLabel', background=ERROR_BG, foreground=ERROR_INK)
    style.layout('Vertical.TScrollbar', [('Vertical.Scrollbar.trough', {'sticky': 'ns', 'children': [
        ('Vertical.Scrollbar.thumb', {'expand': '1', 'sticky': 'ns'})]})])
    style.configure('Vertical.TScrollbar', arrowsize=px(8), background='#cbd5e3', troughcolor=BG,
                    lightcolor='#cbd5e3', darkcolor='#cbd5e3', bordercolor='#cbd5e3',
                    relief='flat', borderwidth=0, gripcount=0)
    style.map('Vertical.TScrollbar', background=[('active', '#a5b5cb')])
    style.configure('Horizontal.TProgressbar', background=BLUE, troughcolor=SIDE, thickness=px(5),
                    borderwidth=0, lightcolor=BLUE, darkcolor=BLUE, bordercolor=SIDE)

    assets = []
    radius = px(7)
    size = (px(96), px(32))

    def rounded(fill, outline=None, backdrop=None):
        tile = tk.PhotoImage(master=root, width=size[0], height=size[1])
        if backdrop is not None:
            tile.put(backdrop, to=(0, 0, *size))
        layers = [(0, fill)] if outline is None else [(0, outline), (px(1), fill)]
        for border, colour in layers:
            for y in range(border, size[1]-border):
                corner = max(0, radius-min(y, size[1]-1-y)-1)
                inset = radius-int(math.sqrt((radius-border)**2-corner**2)) if corner else border
                tile.put(colour, to=(inset, y, size[0]-inset, y+1))
        assets.append(tile)
        return tile

    normal, hover = rounded(SIDE), rounded(HOVER)
    selected = rounded(SELECTED)
    disabled = rounded(DISABLED_FILL, DISABLED_LINE, backdrop=BG)
    focus, selected_focus = rounded(SIDE, BLUE), rounded(SELECTED, BLUE)
    style.element_create('App.button', 'image', normal,
                         ('disabled', disabled), ('selected focus', selected_focus), ('focus', focus),
                         ('selected', selected), ('active', hover), border=radius+1, padding=0, width=px(18), height=px(18))
    style.element_create('App.primary', 'image', selected, ('disabled', disabled),
                         ('focus', selected_focus), ('active', rounded('#cfe4ff')),
                         border=radius+1, padding=0, width=px(18), height=px(18))
    style.element_create('App.search', 'image', normal, ('focus', focus),
                         border=radius+1, padding=0, width=px(18), height=px(18))
    style.element_create('App.menu_button', 'image', rounded(SIDE, backdrop=SIDE),
                         ('selected focus', rounded(SELECTED, BLUE, backdrop=SIDE)),
                         ('selected', rounded(SELECTED, backdrop=SIDE)),
                         ('focus', rounded(SIDE, BLUE, backdrop=SIDE)),
                         ('active', rounded(BG, backdrop=SIDE)),
                         border=radius+1, padding=0, width=px(18), height=px(18))
    arrow = tk.PhotoImage(master=root, width=px(17), height=px(10))
    for y in range(px(4)):
        x = px(9)
        arrow.put(BUTTON_INK, to=(x+y, px(2)+y, x+y+px(2), px(2)+y+1))
        arrow.put(BUTTON_INK, to=(x+2*px(4)-y-1, px(2)+y, x+2*px(4)-y, px(2)+y+1))
    spacer = tk.PhotoImage(master=root, width=arrow.width(), height=arrow.height())
    assets.extend((arrow, spacer))
    style.element_create('App.chevron', 'image', arrow)
    style.element_create('App.chevronSpace', 'image', spacer)

    for name, element, anchor, padding in (
            ('TButton', 'App.button', 'center', (10, 6)),
            ('Primary.TButton', 'App.primary', 'center', (10, 6)),
            ('Nav.TRadiobutton', 'App.button', 'w', (14, 9)),
            ('Choice.TButton', 'App.button', 'center', (10, 6)),
            ('Menubar.TButton', 'App.menu_button', 'center', (11, 2))):
        label = [('Button.label', {'sticky': 'nswe'})]
        if name == 'Choice.TButton':
            # Balance the trailing arrow so every toolbar label shares its button's centre.
            label[:0] = [('App.chevron', {'side': 'right', 'sticky': 'e'}),
                         ('App.chevronSpace', {'side': 'left', 'sticky': 'w'})]
        style.layout(name, [(element, {'sticky': 'nswe', 'children': [
            ('Button.padding', {'sticky': 'nswe', 'children': label})]})])
        style.configure(name, padding=tuple(px(n) for n in padding),
                        foreground=BUTTON_INK, font=BUTTON_FONT, anchor=anchor)
        style.map(name, foreground=[('disabled', BUTTON_INK), ('selected', BUTTON_INK)])
    style.layout('Search.TFrame', [('App.search', {'sticky': 'nswe'})])
    style.configure('Nav.TRadiobutton', background=SIDE)
    style.configure('Menubar.TButton', background=SIDE)
    for name, background in (('Alternate.TButton', ROW_ALT), ('Selected.TButton', SELECTED),
                             ('Alert.TButton', ERROR_BG)):
        style.configure(name, background=background)
        tile = rounded(DISABLED_FILL, DISABLED_LINE, backdrop=background)
        element = name + '.surface'
        style.element_create(element, 'image', normal, ('disabled', tile),
                             ('focus', focus), ('active', hover), border=radius+1, padding=0,
                             width=px(18), height=px(18))
        style.layout(name, [(element, style.layout('TButton')[0][1])])
    style.configure('Search.TFrame', background=BG)
    return assets


class ChoiceMenu:
    """One lightweight popup shared by the toolbar's two choice buttons."""

    def __init__(self, root, px):
        self.root, self.px = root, px
        self.button = None
        self.pick = None
        self.panel = tk.Frame(root, bg=BG, padx=px(5), pady=px(5),
                              highlightthickness=px(1), highlightbackground=LINE, highlightcolor=LINE)
        self.options = tk.Listbox(self.panel, bg=BG, fg=BUTTON_INK, font=BUTTON_FONT, relief='flat',
                                  bd=0, highlightthickness=0, activestyle='none', exportselection=False,
                                  selectbackground=SELECTED, selectforeground=BUTTON_INK, cursor='hand2')
        self.options.pack(fill='both', expand=True)
        self.options.bind('<ButtonRelease-1>', self.click)
        self.options.bind('<Motion>', lambda e: self.highlight(self.options.nearest(e.y)))
        self.options.bind('<Return>', lambda e: self.accept())
        self.options.bind('<space>', lambda e: self.accept())
        self.options.bind('<Escape>', lambda e: self.dismiss(focus=True) or 'break')
        self.options.bind('<Tab>', lambda e: self.traverse(1))
        self.options.bind('<Shift-Tab>', lambda e: self.traverse(-1))
        self.options.bind('<FocusOut>', self.focus_out)
        root.bind('<Button-1>', self.outside_click, add='+')
        root.bind('<Configure>', self.on_configure, add='+')

    def open(self, button, labels, current, pick):
        if self.button == button:
            self.dismiss(focus=True)
            return
        self.dismiss()
        self.button, self.pick = button, pick
        self.options.delete(0, 'end')
        for index, label in enumerate(labels):
            self.options.insert('end', ('  ✓  ' if index == current else '       ') + label)
        self.options.configure(height=len(labels))
        self.highlight(current)
        self.panel.update_idletasks()
        width = button.winfo_width()
        x = button.winfo_rootx() - self.root.winfo_rootx()
        y = button.winfo_rooty() - self.root.winfo_rooty()
        below = y + button.winfo_height() + self.px(4)
        panel_height = self.panel.winfo_reqheight()
        y = below if below + panel_height <= self.root.winfo_height() else max(0, y-panel_height-self.px(4))
        self.panel.place(x=x, y=y, width=width)
        self.panel.lift()
        self.options.focus_set()

    def highlight(self, index):
        self.options.selection_clear(0, 'end')
        self.options.selection_set(index)
        self.options.activate(index)

    def click(self, event):
        index = self.options.nearest(event.y)
        bounds = self.options.bbox(index)
        if bounds and 0 <= event.x < self.options.winfo_width():
            _, top, _, height = bounds
            if top <= event.y < top + height:
                self.highlight(index)
                return self.accept()
        self.dismiss(focus=True)
        return 'break'

    def accept(self):
        if self.button is not None:
            chosen = self.options.curselection()
            if chosen:
                pick = self.pick
                self.dismiss(focus=True)
                pick(chosen[0])
        return 'break'

    def dismiss(self, focus=False):
        button, self.button = self.button, None
        self.panel.place_forget()
        self.pick = None
        if focus and button is not None:
            button.focus_set()

    def traverse(self, direction):
        if self.button is not None:
            target = self.button.tk_focusNext() if direction > 0 else self.button.tk_focusPrev()
            self.dismiss()
            target.focus_set()
        return 'break'

    def outside_click(self, event):
        if self.button is not None and event.widget not in (self.panel, self.options, self.button):
            self.dismiss()

    def focus_out(self, event):
        # A mouse press focuses its trigger before release invokes the toggle.
        focus = self.root.focus_displayof()
        if self.button is not None and focus not in (self.options, self.button):
            self.dismiss()

    def on_configure(self, event):
        if event.widget == self.root and self.button is not None:
            self.dismiss()


class FittedLabel(tk.Label):
    """Keep long book names legible and mark where the text is clipped."""

    def __init__(self, parent, text_font, **kw):
        super().__init__(parent, font=text_font, width=1, anchor='w', padx=0, **kw)
        self.text_font, self.full_text = text_font, ''
        self.bind('<Configure>', lambda e: self.fit())

    def set_text(self, text):
        if self.full_text != text:
            self.full_text = text
            self.fit()

    def fit(self):
        width = self.winfo_width() - 2
        text = self.full_text
        if width > 0 and self.text_font.measure(text) > width:
            lo, hi = 0, len(text)
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if self.text_font.measure(text[:mid] + '…') <= width:
                    lo = mid
                else:
                    hi = mid - 1
            text = text[:lo] + '…'
        self.configure(text=text)
