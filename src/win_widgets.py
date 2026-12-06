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
ROW_BUTTON_WIDTH = 8
ROW_BUTTON_STYLES = {BG: 'Row.TButton', ROW_ALT: 'Alternate.TButton', SELECTED: 'Selected.TButton'}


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
    # Most controls fit within one copy of the image's centre in each direction.
    size = (px(208), px(40))

    def rounded(fill, outline=None, backdrop=BG, dimensions=size):
        width, height = dimensions
        tile = tk.PhotoImage(master=root, width=width, height=height)
        tile.put(backdrop, to=(0, 0, width, height))
        layers = [(0, fill)] if outline is None else [(0, outline), (px(1), fill)]
        for border, colour in layers:
            for y in range(border, height-border):
                corner = max(0, radius-min(y, height-1-y)-1)
                inset = radius-int(math.sqrt((radius-border)**2-corner**2)) if corner else border
                tile.put(colour, to=(inset, y, width-inset, y+1))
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
    style.element_create('App.nav_button', 'image', rounded(SIDE, backdrop=SIDE),
                         ('disabled', rounded(DISABLED_FILL, DISABLED_LINE, SIDE)),
                         ('selected focus', rounded(SELECTED, BLUE, SIDE)), ('focus', rounded(SIDE, BLUE, SIDE)),
                         ('selected', rounded(SELECTED, backdrop=SIDE)), ('active', rounded(HOVER, backdrop=SIDE)),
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
            ('Nav.TRadiobutton', 'App.nav_button', 'w', (14, 9)),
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
    button_layout = style.layout('TButton')[0][1]
    style.configure('Alert.TButton', background=ERROR_BG)
    style.element_create('Alert.TButton.surface', 'image', rounded(SIDE, backdrop=ERROR_BG),
                         ('disabled', rounded(DISABLED_FILL, DISABLED_LINE, backdrop=ERROR_BG)),
                         ('focus', rounded(SIDE, BLUE, ERROR_BG)), ('active', rounded(HOVER, backdrop=ERROR_BG)),
                         border=radius+1, padding=0,
                         width=px(18), height=px(18))
    style.layout('Alert.TButton', [('Alert.TButton.surface', button_layout)])

    # Row actions have a fixed size. Prepaint each background at that size so
    # repainting the list during a drag doesn't tile the button's image.
    probe = ttk.Button(root, width=ROW_BUTTON_WIDTH)
    row_size = probe.winfo_reqwidth(), probe.winfo_reqheight()
    probe.destroy()
    for background, name in ROW_BUTTON_STYLES.items():
        style.configure(name, background=background)
        element = name + '.surface'
        style.element_create(
            element, 'image', rounded(SIDE, backdrop=background, dimensions=row_size),
            ('disabled', rounded(DISABLED_FILL, DISABLED_LINE, background, row_size)),
            ('focus', rounded(SIDE, BLUE, background, row_size)),
            ('active', rounded(HOVER, backdrop=background, dimensions=row_size)),
            width=px(18), height=px(18))
        style.layout(name, [(element, button_layout)])
    style.configure('Search.TFrame', background=BG)
    return assets


class FittedText:
    """Cache text measurements as a label's available width changes."""

    def __init__(self, text_font):
        self.text_font, self.full_text = text_font, ''
        self.full_width = 0
        self.displayed_text, self.fitted_width = '', None
        self.prefix_widths = {}

    def set_text(self, text):
        if self.full_text != text:
            self.full_text = text
            self.full_width = self.text_font.measure(text)
            self.fitted_width = None
            self.prefix_widths.clear()
            return True
        return False

    def fit(self, width):
        if width == self.fitted_width:
            return self.displayed_text
        self.fitted_width = width
        text = self.full_text
        if 0 < width < self.full_width:
            lo, hi = 0, len(text)
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if mid not in self.prefix_widths:
                    self.prefix_widths[mid] = self.text_font.measure(text[:mid] + '…')
                if self.prefix_widths[mid] <= width:
                    lo = mid
                else:
                    hi = mid - 1
            text = text[:lo] + '…'
        self.displayed_text = text
        return text


class FittedLabel(tk.Label):
    def __init__(self, parent, text_font, **kw):
        super().__init__(parent, font=text_font, width=1, anchor='w', padx=0, **kw)
        self.text = FittedText(text_font)
        self.bind('<Configure>', lambda event: self.fit(event.width))

    def set_text(self, text):
        if self.text.set_text(text):
            self.fit(self.winfo_width())

    def fit(self, width):
        previous = self.text.displayed_text
        text = self.text.fit(width-2)
        if text != previous:
            self.configure(text=text)


class BookRow:
    """Draw a visible row on the shared canvas and retain its real action button."""

    def __init__(self, canvas, slot, fonts, px, action):
        self.canvas, self.px = canvas, px
        self.tag = f'book-row-{slot}'
        self.book = self.position = None
        self.title_width = 0
        items = {'tags': self.tag, 'state': 'hidden'}
        self.background = canvas.create_rectangle(0, 0, 0, 0, outline='', **items)
        self.labels = [canvas.create_text(0, 0, anchor='w', fill=color, font=text_font, **items)
                       for color, text_font in zip((INK, MUTED), fonts)]
        self.names = [FittedText(text_font) for text_font in fonts]
        self.primary = canvas.create_text(0, 0, anchor='w', font=fonts[1], **items)
        self.secondary = canvas.create_text(0, 0, anchor='w', font=(FONT, 8), fill=MUTED, **items)
        self.button = ttk.Button(canvas, width=ROW_BUTTON_WIDTH, command=lambda: action(self.book))
        self.action = canvas.create_window(0, 0, window=self.button, **items)

    def layout(self, width, top, height, columns):
        position = width, top, height, columns
        previous = self.position
        if position == previous:
            return
        self.position = position
        left, title_width, status, action = columns
        old_width, old_top, old_height, old_columns = previous or (0, None, None, (None, None, None, None))
        old_left, _, old_status, old_action = old_columns
        vertical_changed = (top, height) != (old_top, old_height)
        center = top + height//2
        upper, lower = center-self.px(10), center+self.px(9)
        if vertical_changed or width != old_width:
            self.canvas.coords(self.background, 0, top, width, top+height)
        if vertical_changed or left != old_left:
            self.canvas.coords(self.labels[0], left, upper)
            self.canvas.coords(self.labels[1], left, lower)
        if vertical_changed or status != old_status:
            self.canvas.coords(self.primary, status, upper)
            self.canvas.coords(self.secondary, status, lower)
        if vertical_changed or action != old_action:
            self.canvas.coords(self.action, action, center)
        if title_width != self.title_width:
            self.title_width = title_width
            self.fit_names()

    def show(self, book, background, status, color, detail, **button):
        if self.book is None:
            self.canvas.itemconfigure(self.tag, state='normal')
        elif self.book.id != book.id:
            self.release_button()
        self.book = book
        self.canvas.itemconfigure(self.background, fill=background)
        self.names[0].set_text(book.title)
        self.names[1].set_text(book.author)
        self.fit_names()
        self.canvas.itemconfigure(self.primary, text='●  ' + status, fill=color)
        self.canvas.itemconfigure(self.secondary, text=detail)
        self.button.configure(style=ROW_BUTTON_STYLES[background], **button)

    def fit_names(self):
        for item, name in zip(self.labels, self.names):
            previous = name.displayed_text
            shown = name.fit(self.title_width)
            if shown != previous:
                self.canvas.itemconfigure(item, text=shown)

    def hide(self):
        if self.book is not None:
            self.book = None
            self.release_button()
            self.canvas.itemconfigure(self.tag, state='hidden')

    def release_button(self):
        # Input begun on the old book must not carry over to a recycled row.
        self.button.state(('!pressed',))
        if self.button.focus_get() == self.button:
            self.canvas.focus_set()
