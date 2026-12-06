"""Title-bar menu controls and their themed command pop-up."""
import tkinter as tk
from tkinter import font, ttk

from win_frame import MenuWindow, bind_window_event
from win_widgets import BLUE, BUTTON_FONT, BUTTON_INK, LINE, MUTED, SELECTED

PANEL = '#fbfcfe'
PANEL_PADDING, ROW_HEIGHT, ROW_INSET = 6, 29, 5
LABEL_INSET = 28
HOVER_INTERVAL_MS = 6


class MenuPopup(tk.Toplevel):
    def __init__(self, root, px):
        super().__init__(root)
        self.root, self.px = root, px
        self.native_window = None
        self.withdraw()
        self.overrideredirect(True)
        self.attributes('-topmost', root.attributes('-topmost'))
        self.canvas = tk.Canvas(self, bg=PANEL, bd=0, highlightthickness=0, takefocus=True)
        self.canvas.pack(fill='both', expand=True)

    def show(self, x, y, width, height):
        opening = self.state() == 'withdrawn'
        if opening:
            self.geometry(f'{width}x{height}')
            self.update_idletasks()
            if self.native_window is None:
                self.native_window = MenuWindow(self, self.root)
        self.native_window.place(x, y, width, height, self.px(9))
        if opening:
            self.deiconify()
            self.lift()
            self.update_idletasks()

    def draw_label(self, label, top, checked=False, enabled=True):
        px = self.px
        middle = top + px(ROW_HEIGHT) // 2
        if checked:
            self.canvas.create_text(px(15), middle, text='✓', fill=BLUE, font=BUTTON_FONT)
        self.canvas.create_text(px(LABEL_INSET), middle, anchor='w', text=label,
                                font=BUTTON_FONT, fill=BUTTON_INK if enabled else MUTED)

    def highlight(self, width, bounds):
        self.canvas.delete('highlight')
        if bounds is None:
            return
        x, right, radius = self.px(ROW_INSET), width-self.px(ROW_INSET), self.px(5)
        top, bottom = bounds
        self.canvas.create_polygon(
            x+radius, top, right-radius, top, right, top, right, top+radius,
            right, bottom-radius, right, bottom, right-radius, bottom, x+radius, bottom,
            x, bottom, x, bottom-radius, x, top+radius, x, top,
            smooth=True, splinesteps=12, outline='', fill=SELECTED, tags='highlight')
        self.canvas.tag_lower('highlight')


class ChoiceMenu:
    """One choice popup shared by sorting, export format, and concurrency."""

    def __init__(self, root, px):
        self.root, self.px = root, px
        self.button = self.pick = self.active = None
        self.popup = MenuPopup(root, px)
        self.canvas = self.popup.canvas
        self.font = font.Font(root=root, font=BUTTON_FONT)
        self.padding, self.row_height = px(PANEL_PADDING), px(ROW_HEIGHT)
        self.canvas.bind('<Motion>', self.motion)
        self.canvas.bind('<ButtonRelease-1>', self.click)
        self.canvas.bind('<KeyPress>', self.key)
        self.canvas.bind('<FocusOut>', lambda e: root.after_idle(self.check_focus))
        root.bind('<Button-1>', self.outside_click, add='+')
        for sequence in ('<Configure>', '<Unmap>'):
            bind_window_event(root, sequence, lambda e: self.dismiss())

    def open(self, button, labels, current, pick):
        if self.button == button:
            self.dismiss(focus=True)
            return
        self.dismiss()
        self.button, self.pick = button, pick
        self.count = len(labels)
        px = self.px
        self.width = max(button.winfo_width(), max(map(self.font.measure, labels)) + px(LABEL_INSET+14))
        height = self.padding*2 + self.row_height*self.count
        self.canvas.delete('all')
        for index, label in enumerate(labels):
            self.popup.draw_label(label, self.padding + index*self.row_height, checked=index == current)
        self.highlight(current)

        left, top = self.root.winfo_rootx(), self.root.winfo_rooty()
        right, bottom = left+self.root.winfo_width(), top+self.root.winfo_height()
        x = max(left, min(button.winfo_rootx(), right-self.width))
        button_top = button.winfo_rooty()
        y = button_top + button.winfo_height() + px(4)
        if y + height > bottom:
            y = max(top, button_top-height-px(4))
        self.popup.show(x, y, self.width, height)
        if self.button is not None:
            self.canvas.focus_set()

    def item_at(self, event):
        if self.button is not None and self.px(ROW_INSET) <= event.x < self.width-self.px(ROW_INSET):
            index = (event.y-self.padding) // self.row_height
            if 0 <= index < self.count:
                return index
        return None

    def highlight(self, index):
        self.active = index
        top = self.padding + index*self.row_height
        self.popup.highlight(self.width, (top, top+self.row_height))

    def motion(self, event):
        index = self.item_at(event)
        if index is not None and index != self.active:
            self.highlight(index)

    def click(self, event):
        index = self.item_at(event)
        if index is not None:
            self.highlight(index)
            return self.accept()
        self.dismiss(focus=True)
        return 'break'

    def key(self, event):
        if self.button is None:
            return
        key = event.keysym
        if key in ('Up', 'Down'):
            step = -1 if key == 'Up' else 1
            self.highlight(max(0, min(self.count-1, self.active+step)))
        elif key in ('Home', 'End'):
            self.highlight(0 if key == 'Home' else self.count-1)
        elif key in ('Return', 'space'):
            return self.accept()
        elif key == 'Escape':
            self.dismiss(focus=True)
        elif key in ('Tab', 'ISO_Left_Tab'):
            target = self.button.tk_focusPrev() if event.state & 1 else self.button.tk_focusNext()
            self.dismiss()
            target.focus_set()
        else:
            return
        return 'break'

    def accept(self):
        if self.button is not None:
            pick, index = self.pick, self.active
            self.dismiss(focus=True)
            pick(index)
        return 'break'

    def dismiss(self, focus=False):
        button, self.button = self.button, None
        if button is not None:
            self.pick = self.active = None
            self.popup.withdraw()
            if focus:
                button.focus_set()

    def outside_click(self, event):
        if self.button is not None and event.widget != self.button:
            button = self.button
            self.dismiss()
            if self.root.focus_lastfor() == button:
                self.root.focus_set()

    def check_focus(self):
        # A press can focus the same trigger before the release toggles it.
        if self.button is not None and self.root.focus_displayof() not in (self.canvas, self.button):
            self.dismiss()


class MenuBar:
    def __init__(self, root, titlebar, px):
        self.root, self.px = root, px
        self.menus, self.buttons = {}, []
        self.current, self.active, self.pressed = None, None, None
        self.previous_focus = None
        self.hover_job = None
        self.popup = MenuPopup(root, px)
        self.canvas = self.popup.canvas
        self.popup.bind('<Motion>', self.motion)
        self.popup.bind('<ButtonPress-1>', self.press)
        self.popup.bind('<ButtonRelease-1>', self.release)
        self.canvas.bind('<KeyPress>', self.key)
        self.canvas.bind('<FocusOut>', lambda e: self.popup.after_idle(self.check_focus))
        for sequence in ('<Configure>', '<Unmap>'):
            bind_window_event(root, sequence, lambda e: self.dismiss())

        for index, (name, shortcut) in enumerate(zip(('文件', '编辑', '视图', '帮助'), 'fevh')):
            button = ttk.Button(titlebar, text=name, width=-1, style='Menubar.TButton',
                                command=lambda i=index: self.toggle(i, keyboard=True))
            button.pack(side='left', fill='y', padx=(px(2), 0), pady=px(4))
            self.menus[name] = tk.Menu(button, tearoff=False)
            self.buttons.append(button)
            button.bind('<ButtonPress-1>', lambda e, i=index: self.toggle(i))
            button.bind('<ButtonRelease-1>', self.release_button)
            for sequence in ('<Down>', '<Return>'):
                button.bind(sequence, lambda e, i=index: self.toggle(i, keyboard=True))
            button.bind('<Left>', lambda e, i=index: self.focus_button(i-1))
            button.bind('<Right>', lambda e, i=index: self.focus_button(i+1))
            for window in (self.root, self.popup):
                window.bind(f'<Alt-KeyPress-{shortcut}>', lambda e, i=index: self.toggle(i, keyboard=True))
        self.root.bind('<F10>', lambda e: self.focus_button(0))

    @staticmethod
    def release_button(event):
        # Dismissing on press can deliver a new Enter event to the trigger.
        # Its regular ttk release binding would then invoke a second toggle.
        event.widget.state(('!pressed',))
        return 'break'

    def focus_button(self, index):
        self.buttons[index % len(self.buttons)].focus_set()
        return 'break'

    def toggle(self, index, keyboard=False):
        if index == self.current:
            self.dismiss()
        else:
            self.post(index, keyboard)
        return 'break'

    def post(self, index, keyboard=False):
        opening = self.current is None
        if opening:
            self.previous_focus = self.root.focus_get()
        else:
            self.buttons[self.current].state(('!selected', '!active', '!pressed'))
        self.current = index
        self.pressed = self.active = None
        button = self.buttons[index]
        button.state(('selected',))
        self.menu = self.menus[button.cget('text')]
        prepare = self.menu.cget('postcommand')
        if prepare:
            self.menu.tk.call(prepare)

        px = self.px
        self.width = px(212)
        self.rows, self.enabled = {}, []
        y = px(PANEL_PADDING)
        self.canvas.delete('all')
        for item in range(self.menu.index('end') + 1):
            kind = self.menu.type(item)
            if kind == 'separator':
                self.canvas.create_line(px(10), y+px(5), self.width-px(10), y+px(5), fill=LINE)
                y += px(11)
                continue
            bottom = y + px(ROW_HEIGHT)
            middle = (y + bottom) // 2
            self.rows[item] = (y, bottom)
            enabled = self.menu.entrycget(item, 'state') != 'disabled'
            if enabled:
                self.enabled.append(item)
            checked = False
            if kind == 'radiobutton':
                variable = self.menu.entrycget(item, 'variable')
                checked = str(self.root.getvar(variable)) == str(self.menu.entrycget(item, 'value'))
            self.popup.draw_label(self.menu.entrycget(item, 'label'), y, checked, enabled)
            shortcut = self.menu.entrycget(item, 'accelerator')
            if shortcut:
                self.canvas.create_text(self.width-px(14), middle, anchor='e', text=shortcut,
                                        font=BUTTON_FONT, fill=MUTED)
            y = bottom
        height = y + px(PANEL_PADDING)
        x = button.winfo_rootx()
        y = button.master.winfo_rooty() + button.master.winfo_height()
        self.popup.show(x, y, self.width, height)
        if opening:
            self.popup.grab_set()
            self.canvas.focus_set()
        if keyboard and self.enabled:
            self.highlight(self.enabled[0])
        self.last_pointer = self.root.winfo_pointerxy()
        if opening:
            self.hover_job = self.root.after(HOVER_INTERVAL_MS, self.switch_hovered_menu)

    def switch_hovered_menu(self):
        # Tk's grab filters title-bar motion while the separate pop-up is open.
        self.hover_job = None
        if self.current is None:
            return
        point = self.root.winfo_pointerxy()
        if point != self.last_pointer and self.pressed is None:
            self.last_pointer = point
            index = self.button_at(*point)
            if index is not None and index != self.current:
                self.post(index)
        if self.current is not None:
            self.hover_job = self.root.after(HOVER_INTERVAL_MS, self.switch_hovered_menu)

    def highlight(self, item):
        if item == self.active:
            return
        self.active = item
        self.popup.highlight(self.width, self.rows.get(item))

    @staticmethod
    def contains(widget, x, y):
        left, top = widget.winfo_rootx(), widget.winfo_rooty()
        return left <= x < left+widget.winfo_width() and top <= y < top+widget.winfo_height()

    def button_at(self, x, y):
        return next((index for index, button in enumerate(self.buttons) if self.contains(button, x, y)), None)

    def item_at(self, event):
        x = event.x_root - self.canvas.winfo_rootx()
        y = event.y_root - self.canvas.winfo_rooty()
        if self.px(ROW_INSET) <= x < self.width-self.px(ROW_INSET):
            return next((item for item in self.enabled if self.rows[item][0] <= y < self.rows[item][1]), None)
        return None

    def motion(self, event):
        if self.current is not None:
            self.highlight(self.item_at(event))

    def press(self, event):
        button = self.button_at(event.x_root, event.y_root)
        if button is not None:
            return self.toggle(button)
        if not self.contains(self.canvas, event.x_root, event.y_root):
            self.dismiss()
        else:
            self.pressed = self.item_at(event)
            self.highlight(self.pressed)
        return 'break'

    def release(self, event):
        if self.current is not None and self.pressed is not None:
            item, self.pressed = self.pressed, None
            if self.item_at(event) == item:
                self.invoke(item)
            elif not self.contains(self.canvas, event.x_root, event.y_root):
                self.dismiss()
        return 'break'

    def invoke(self, item):
        menu = self.menu
        self.dismiss()
        menu.invoke(item)

    def key(self, event):
        if self.current is None:
            return
        key = event.keysym
        if key in ('Escape', 'F10'):
            self.dismiss()
        elif key in ('Left', 'Right'):
            self.post((self.current + (-1 if key == 'Left' else 1)) % len(self.buttons), keyboard=True)
        elif key in ('Up', 'Down') and self.enabled:
            step = -1 if key == 'Up' else 1
            if self.active in self.enabled:
                index = self.enabled.index(self.active) + step
            else:
                index = -1 if step < 0 else 0
            self.highlight(self.enabled[index % len(self.enabled)])
        elif key in ('Home', 'End') and self.enabled:
            self.highlight(self.enabled[0 if key == 'Home' else -1])
        elif key in ('Return', 'space') and self.active is not None:
            self.invoke(self.active)
        elif key in ('Tab', 'ISO_Left_Tab'):
            button = self.buttons[self.current]
            target = button.tk_focusPrev() if event.state & 1 else button.tk_focusNext()
            self.dismiss()
            target.focus_set()
        else:
            return
        return 'break'

    def dismiss(self, restore_focus=True):
        if self.current is None:
            return
        self.current = self.active = self.pressed = None
        if self.hover_job is not None:
            self.root.after_cancel(self.hover_job)
            self.hover_job = None
        if self.popup.grab_current() == self.popup:
            self.popup.grab_release()
        self.popup.withdraw()
        # The grab can swallow the old button's Leave event.
        hovered = self.button_at(*self.root.winfo_pointerxy()) if restore_focus else None
        for index, button in enumerate(self.buttons):
            button.state(('!selected', '!pressed', 'active' if index == hovered else '!active'))
        if restore_focus and self.previous_focus is not None and self.previous_focus.winfo_exists():
            self.previous_focus.focus_set()
        self.previous_focus = None

    def check_focus(self):
        if self.current is not None and self.root.focus_displayof() != self.canvas:
            self.dismiss(restore_focus=False)
