"""
Restaurant Management System - Python (Tkinter GUI) + SQL (SQLite)

Features: login with roles (admin/staff), billing with cart, menu management,
order history, sales reports with bar chart, bill export.

Run:  python restaurant_app.py
Logins:  admin / admin123   (full access)
         staff / staff123   (billing, orders, reports)
"""

import hashlib
import sqlite3
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, messagebox, ttk

DB_FILE = "restaurant.db"
GST_RATE = 0.05

DEFAULT_MENU = [
    ("Masala Dosa", "Breakfast", 80), ("Idli (2 pcs)", "Breakfast", 40),
    ("Veg Biryani", "Main Course", 180), ("Paneer Butter Masala", "Main Course", 220),
    ("Chicken Biryani", "Main Course", 250), ("Parotta", "Main Course", 25),
    ("Gulab Jamun", "Dessert", 60), ("Ice Cream", "Dessert", 70),
    ("Filter Coffee", "Drinks", 30), ("Fresh Lime Juice", "Drinks", 45),
]


def hash_pw(password):
    return hashlib.sha256(password.encode()).hexdigest()


# =====================  DATABASE LAYER (SQL)  =====================
class DB:
    def __init__(self, path=DB_FILE):
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('admin','staff'))
            );
            CREATE TABLE IF NOT EXISTS menu (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                category TEXT NOT NULL,
                price REAL NOT NULL CHECK (price > 0),
                active INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                table_no INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                cashier TEXT NOT NULL,
                subtotal REAL NOT NULL,
                discount REAL NOT NULL,
                gst REAL NOT NULL,
                total REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS order_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL REFERENCES orders(id),
                item_id INTEGER NOT NULL REFERENCES menu(id),
                qty INTEGER NOT NULL CHECK (qty > 0),
                price REAL NOT NULL
            );
        """)
        if self.conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
            self.conn.executemany(
                "INSERT INTO users (username, password_hash, role) VALUES (?,?,?)",
                [("admin", hash_pw("admin123"), "admin"),
                 ("staff", hash_pw("staff123"), "staff")])
        if self.conn.execute("SELECT COUNT(*) FROM menu").fetchone()[0] == 0:
            self.conn.executemany(
                "INSERT INTO menu (name, category, price) VALUES (?,?,?)", DEFAULT_MENU)
        self.conn.commit()

    def login(self, username, password):
        row = self.conn.execute(
            "SELECT role FROM users WHERE username=? AND password_hash=?",
            (username, hash_pw(password))).fetchone()
        return row["role"] if row else None

    # ---- menu ----
    def menu_items(self, search=""):
        return self.conn.execute(
            "SELECT * FROM menu WHERE active=1 AND name LIKE ? ORDER BY category, name",
            (f"%{search}%",)).fetchall()

    def add_item(self, name, category, price):
        with self.conn:
            self.conn.execute(
                "INSERT INTO menu (name, category, price) VALUES (?,?,?)",
                (name, category, price))

    def update_item(self, item_id, name, category, price):
        with self.conn:
            self.conn.execute(
                "UPDATE menu SET name=?, category=?, price=? WHERE id=?",
                (name, category, price, item_id))

    def delete_item(self, item_id):  # soft delete keeps old bills valid
        with self.conn:
            self.conn.execute("UPDATE menu SET active=0 WHERE id=?", (item_id,))

    # ---- orders ----
    def create_order(self, table_no, cart, discount_pct, cashier):
        subtotal = sum(price * qty for _, _, price, qty in cart)
        discount = subtotal * discount_pct / 100
        gst = (subtotal - discount) * GST_RATE
        total = subtotal - discount + gst
        with self.conn:  # transaction
            cur = self.conn.execute(
                "INSERT INTO orders (table_no, created_at, cashier, subtotal, discount, gst, total)"
                " VALUES (?,?,?,?,?,?,?)",
                (table_no, datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                 cashier, subtotal, discount, gst, total))
            oid = cur.lastrowid
            self.conn.executemany(
                "INSERT INTO order_items (order_id, item_id, qty, price) VALUES (?,?,?,?)",
                [(oid, item_id, qty, price) for item_id, _, price, qty in cart])
        return oid

    def orders(self):
        return self.conn.execute("SELECT * FROM orders ORDER BY id DESC").fetchall()

    def order_detail(self, order_id):
        order = self.conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        items = self.conn.execute(
            """SELECT m.name, oi.qty, oi.price FROM order_items oi
               JOIN menu m ON m.id = oi.item_id WHERE oi.order_id=?""",
            (order_id,)).fetchall()
        return order, items

    # ---- reports ----
    def summary(self, today_only):
        where = "WHERE date(created_at)=date('now','localtime')" if today_only else ""
        return self.conn.execute(
            f"SELECT COUNT(*) n, COALESCE(SUM(total),0) revenue, "
            f"COALESCE(AVG(total),0) avg FROM orders {where}").fetchone()

    def top_items(self, limit=5):
        return self.conn.execute(
            """SELECT m.name, SUM(oi.qty) sold FROM order_items oi
               JOIN menu m ON m.id = oi.item_id
               GROUP BY m.id ORDER BY sold DESC LIMIT ?""", (limit,)).fetchall()

    def category_revenue(self):
        return self.conn.execute(
            """SELECT m.category, SUM(oi.qty*oi.price) revenue FROM order_items oi
               JOIN menu m ON m.id = oi.item_id
               GROUP BY m.category ORDER BY revenue DESC""").fetchall()

    def daily_revenue(self, days=7):
        return self.conn.execute(
            """SELECT date(created_at) d, SUM(total) revenue FROM orders
               GROUP BY d ORDER BY d DESC LIMIT ?""", (days,)).fetchall()[::-1]


def bill_text(db, order_id):
    o, items = db.order_detail(order_id)
    lines = ["=" * 44, "          RESTAURANT BILL",
             f"  Bill #{o['id']}   Table: {o['table_no']}   {o['created_at'][:16]}",
             f"  Cashier: {o['cashier']}", "-" * 44]
    for it in items:
        lines.append(f"{it['name']:<22}{it['qty']:>3} x {it['price']:>5.0f} = {it['qty'] * it['price']:>6.0f}")
    lines += ["-" * 44,
              f"{'Subtotal':<32}{o['subtotal']:>10.2f}",
              f"{'Discount':<32}{-o['discount']:>10.2f}",
              f"{'GST (5%)':<32}{o['gst']:>10.2f}",
              f"{'TOTAL':<32}{o['total']:>10.2f}", "=" * 44, "   Thank you! Visit again."]
    return "\n".join(lines)


def show_bill(parent, db, order_id):
    win = tk.Toplevel(parent)
    win.title(f"Bill #{order_id}")
    text = tk.Text(win, width=48, height=22, font=("Courier New", 10))
    content = bill_text(db, order_id)
    text.insert("1.0", content)
    text.config(state="disabled")
    text.pack(padx=10, pady=10)

    def save():
        path = filedialog.asksaveasfilename(
            defaultextension=".txt", initialfile=f"bill_{order_id}.txt")
        if path:
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)
            messagebox.showinfo("Saved", "Bill saved.", parent=win)

    ttk.Button(win, text="Save as .txt", command=save).pack(pady=(0, 10))


# =====================  GUI TABS  =====================
class BillingTab(ttk.Frame):
    def __init__(self, parent, app, on_order):
        super().__init__(parent)
        self.app, self.on_order = app, on_order
        self.cart = {}  # item_id -> [name, price, qty]

        left = ttk.LabelFrame(self, text="Menu")
        left.pack(side="left", fill="both", expand=True, padx=8, pady=8)
        self.search = tk.StringVar()
        self.search.trace_add("write", lambda *_: self.load_menu())
        ttk.Entry(left, textvariable=self.search).pack(fill="x", padx=6, pady=6)
        self.menu_tree = ttk.Treeview(left, columns=("name", "cat", "price"),
                                      show="headings", height=14)
        for col, w in (("name", 170), ("cat", 100), ("price", 60)):
            self.menu_tree.heading(col, text=col.title())
            self.menu_tree.column(col, width=w)
        self.menu_tree.pack(fill="both", expand=True, padx=6)
        self.menu_tree.bind("<Double-1>", lambda e: self.add_to_cart())
        row = ttk.Frame(left)
        row.pack(pady=8)
        ttk.Label(row, text="Qty:").pack(side="left")
        self.qty = tk.Spinbox(row, from_=1, to=50, width=5)
        self.qty.pack(side="left", padx=6)
        ttk.Button(row, text="Add to cart", command=self.add_to_cart).pack(side="left")

        right = ttk.LabelFrame(self, text="Current Order")
        right.pack(side="left", fill="both", expand=True, padx=8, pady=8)
        self.cart_tree = ttk.Treeview(right, columns=("name", "qty", "amt"),
                                      show="headings", height=10)
        for col, w in (("name", 170), ("qty", 50), ("amt", 80)):
            self.cart_tree.heading(col, text=col.title())
            self.cart_tree.column(col, width=w)
        self.cart_tree.pack(fill="both", expand=True, padx=6, pady=6)
        btns = ttk.Frame(right)
        btns.pack()
        ttk.Button(btns, text="Remove selected", command=self.remove).pack(side="left", padx=4)
        ttk.Button(btns, text="Clear", command=self.clear).pack(side="left", padx=4)

        form = ttk.Frame(right)
        form.pack(pady=8)
        ttk.Label(form, text="Table no:").grid(row=0, column=0, sticky="e")
        self.table = ttk.Entry(form, width=8)
        self.table.grid(row=0, column=1, padx=6)
        ttk.Label(form, text="Discount %:").grid(row=1, column=0, sticky="e")
        self.disc = ttk.Entry(form, width=8)
        self.disc.insert(0, "0")
        self.disc.grid(row=1, column=1, padx=6, pady=4)
        self.disc.bind("<KeyRelease>", lambda e: self.totals())
        self.total_lbl = ttk.Label(right, text="", font=("Arial", 11, "bold"))
        self.total_lbl.pack()
        ttk.Button(right, text="Generate Bill", command=self.generate).pack(pady=8)
        self.load_menu()
        self.totals()

    def load_menu(self):
        self.menu_tree.delete(*self.menu_tree.get_children())
        for m in self.app.db.menu_items(self.search.get()):
            self.menu_tree.insert("", "end", iid=str(m["id"]),
                                  values=(m["name"], m["category"], f"{m['price']:.0f}"))

    def add_to_cart(self):
        sel = self.menu_tree.selection()
        if not sel:
            messagebox.showwarning("Select item", "Pick an item from the menu first.")
            return
        try:
            qty = int(self.qty.get())
            if qty <= 0:
                raise ValueError
        except ValueError:
            messagebox.showerror("Invalid", "Quantity must be a positive number.")
            return
        iid = int(sel[0])
        name, _, price = self.menu_tree.item(sel[0])["values"]
        if iid in self.cart:
            self.cart[iid][2] += qty
        else:
            self.cart[iid] = [name, float(price), qty]
        self.refresh_cart()

    def remove(self):
        for sel in self.cart_tree.selection():
            self.cart.pop(int(sel), None)
        self.refresh_cart()

    def clear(self):
        self.cart.clear()
        self.refresh_cart()

    def refresh_cart(self):
        self.cart_tree.delete(*self.cart_tree.get_children())
        for iid, (name, price, qty) in self.cart.items():
            self.cart_tree.insert("", "end", iid=str(iid),
                                  values=(name, qty, f"{price * qty:.0f}"))
        self.totals()

    def discount_value(self):
        try:
            d = float(self.disc.get() or 0)
            return d if 0 <= d <= 50 else None
        except ValueError:
            return None

    def totals(self):
        sub = sum(p * q for _, p, q in self.cart.values())
        d = self.discount_value()
        if d is None:
            self.total_lbl.config(text="Discount must be 0-50")
            return
        after = sub * (1 - d / 100)
        self.total_lbl.config(
            text=f"Subtotal {sub:.2f} | Total with GST {after * (1 + GST_RATE):.2f}")

    def generate(self):
        if not self.cart:
            messagebox.showwarning("Empty", "Add items to the order first.")
            return
        try:
            table_no = int(self.table.get())
        except ValueError:
            messagebox.showerror("Invalid", "Enter a valid table number.")
            return
        d = self.discount_value()
        if d is None:
            messagebox.showerror("Invalid", "Discount must be between 0 and 50.")
            return
        cart = [(iid, n, p, q) for iid, (n, p, q) in self.cart.items()]
        try:
            oid = self.app.db.create_order(table_no, cart, d, self.app.user)
        except sqlite3.Error as e:
            messagebox.showerror("Database error", str(e))
            return
        self.clear()
        self.table.delete(0, "end")
        show_bill(self, self.app.db, oid)
        self.on_order()


class MenuTab(ttk.Frame):
    def __init__(self, parent, app, on_change):
        super().__init__(parent)
        self.app, self.on_change = app, on_change
        self.tree = ttk.Treeview(self, columns=("id", "name", "cat", "price"),
                                 show="headings", height=16)
        for col, w in (("id", 40), ("name", 220), ("cat", 130), ("price", 80)):
            self.tree.heading(col, text=col.title())
            self.tree.column(col, width=w)
        self.tree.pack(side="left", fill="both", expand=True, padx=8, pady=8)
        self.tree.bind("<<TreeviewSelect>>", self.fill_form)

        form = ttk.LabelFrame(self, text="Item details")
        form.pack(side="left", fill="y", padx=8, pady=8)
        self.entries = {}
        for i, label in enumerate(("Name", "Category", "Price")):
            ttk.Label(form, text=label).grid(row=i, column=0, padx=6, pady=6, sticky="e")
            e = ttk.Entry(form, width=24)
            e.grid(row=i, column=1, padx=6)
            self.entries[label] = e
        ttk.Button(form, text="Add new", command=self.add).grid(row=3, column=0, columnspan=2, pady=4)
        ttk.Button(form, text="Update selected", command=self.update).grid(row=4, column=0, columnspan=2, pady=4)
        ttk.Button(form, text="Delete selected", command=self.delete).grid(row=5, column=0, columnspan=2, pady=4)
        self.refresh()

    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        for m in self.app.db.menu_items():
            self.tree.insert("", "end", iid=str(m["id"]),
                             values=(m["id"], m["name"], m["category"], f"{m['price']:.0f}"))

    def fill_form(self, _=None):
        sel = self.tree.selection()
        if sel:
            _, name, cat, price = self.tree.item(sel[0])["values"]
            for key, val in zip(("Name", "Category", "Price"), (name, cat, price)):
                self.entries[key].delete(0, "end")
                self.entries[key].insert(0, val)

    def read_form(self):
        name = self.entries["Name"].get().strip()
        cat = self.entries["Category"].get().strip() or "General"
        try:
            price = float(self.entries["Price"].get())
            if not name or price <= 0:
                raise ValueError
        except ValueError:
            messagebox.showerror("Invalid", "Enter a name and a positive price.")
            return None
        return name, cat, price

    def run(self, fn, *args):
        try:
            fn(*args)
        except sqlite3.IntegrityError:
            messagebox.showerror("Error", "An item with that name already exists.")
            return
        self.refresh()
        self.on_change()

    def add(self):
        data = self.read_form()
        if data:
            self.run(self.app.db.add_item, *data)

    def update(self):
        sel = self.tree.selection()
        data = self.read_form()
        if sel and data:
            self.run(self.app.db.update_item, int(sel[0]), *data)
        elif not sel:
            messagebox.showwarning("Select", "Select an item to update.")

    def delete(self):
        sel = self.tree.selection()
        if sel and messagebox.askyesno("Confirm", "Remove this item from the menu?"):
            self.run(self.app.db.delete_item, int(sel[0]))


class OrdersTab(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.tree = ttk.Treeview(self, columns=("id", "table", "time", "cashier", "total"),
                                 show="headings", height=18)
        for col, w in (("id", 60), ("table", 60), ("time", 160), ("cashier", 100), ("total", 100)):
            self.tree.heading(col, text=col.title())
            self.tree.column(col, width=w)
        self.tree.pack(fill="both", expand=True, padx=8, pady=8)
        self.tree.bind("<Double-1>", self.open_bill)
        ttk.Label(self, text="Double-click an order to view its bill").pack(pady=(0, 8))
        self.refresh()

    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        for o in self.app.db.orders():
            self.tree.insert("", "end", iid=str(o["id"]),
                             values=(o["id"], o["table_no"], o["created_at"],
                                     o["cashier"], f"{o['total']:.2f}"))

    def open_bill(self, _):
        sel = self.tree.selection()
        if sel:
            show_bill(self, self.app.db, int(sel[0]))


class ReportsTab(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        top = ttk.Frame(self)
        top.pack(fill="x", padx=8, pady=8)
        ttk.Button(top, text="Refresh", command=self.refresh).pack(side="right")
        self.text = tk.Text(self, height=14, width=60, font=("Courier New", 10), state="disabled")
        self.text.pack(side="left", fill="y", padx=8)
        self.canvas = tk.Canvas(self, width=380, height=260, bg="white", highlightthickness=1)
        self.canvas.pack(side="left", padx=8, pady=8)
        self.refresh()

    def refresh(self):
        db = self.app.db
        t, a = db.summary(True), db.summary(False)
        lines = ["TODAY", f"  Orders  : {t['n']}", f"  Revenue : Rs. {t['revenue']:.2f}",
                 f"  Average : Rs. {t['avg']:.2f}", "", "ALL TIME",
                 f"  Orders  : {a['n']}", f"  Revenue : Rs. {a['revenue']:.2f}", "",
                 "TOP SELLING ITEMS"]
        lines += [f"  {r['name']:<24}{r['sold']:>4}" for r in db.top_items()] or ["  (none yet)"]
        lines += ["", "REVENUE BY CATEGORY"]
        lines += [f"  {r['category']:<16}Rs. {r['revenue']:.2f}" for r in db.category_revenue()] or ["  (none yet)"]
        self.text.config(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", "\n".join(lines))
        self.text.config(state="disabled")
        self.draw_chart(db.daily_revenue())

    def draw_chart(self, data):
        c = self.canvas
        c.delete("all")
        c.create_text(190, 14, text="Revenue - last days", font=("Arial", 10, "bold"))
        if not data:
            c.create_text(190, 130, text="No sales yet")
            return
        peak = max(r["revenue"] for r in data)
        bar_w = 340 / len(data)
        for i, r in enumerate(data):
            h = (r["revenue"] / peak) * 170
            x0 = 25 + i * bar_w
            c.create_rectangle(x0 + 6, 220 - h, x0 + bar_w - 6, 220, fill="#4a90d9")
            c.create_text(x0 + bar_w / 2, 210 - h, text=f"{r['revenue']:.0f}", font=("Arial", 8))
            c.create_text(x0 + bar_w / 2, 235, text=r["d"][5:], font=("Arial", 8))


# =====================  MAIN APP  =====================
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Restaurant Management System")
        self.geometry("960x560")
        ttk.Style(self).theme_use("clam")
        self.db = DB()
        self.user = self.role = None
        self.show_login()

    def clear(self):
        for w in self.winfo_children():
            w.destroy()

    def show_login(self):
        self.clear()
        box = ttk.LabelFrame(self, text="Login")
        box.place(relx=0.5, rely=0.45, anchor="center")
        ttk.Label(box, text="Username").grid(row=0, column=0, padx=10, pady=8, sticky="e")
        user = ttk.Entry(box, width=22)
        user.grid(row=0, column=1, padx=10)
        ttk.Label(box, text="Password").grid(row=1, column=0, padx=10, pady=8, sticky="e")
        pw = ttk.Entry(box, width=22, show="*")
        pw.grid(row=1, column=1, padx=10)

        def attempt(_=None):
            role = self.db.login(user.get().strip(), pw.get())
            if role:
                self.user, self.role = user.get().strip(), role
                self.show_main()
            else:
                messagebox.showerror("Login failed", "Wrong username or password.")

        ttk.Button(box, text="Login", command=attempt).grid(row=2, column=0, columnspan=2, pady=12)
        pw.bind("<Return>", attempt)
        user.focus()

    def show_main(self):
        self.clear()
        header = ttk.Frame(self)
        header.pack(fill="x", padx=8, pady=4)
        ttk.Label(header, text=f"Logged in: {self.user} ({self.role})").pack(side="left")
        ttk.Button(header, text="Logout", command=self.show_login).pack(side="right")

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=8, pady=4)
        self.orders_tab = OrdersTab(nb, self)
        self.reports_tab = ReportsTab(nb, self)
        self.billing_tab = BillingTab(nb, self, self.after_order)
        nb.add(self.billing_tab, text="  Billing  ")
        if self.role == "admin":
            self.menu_tab = MenuTab(nb, self, self.billing_tab.load_menu)
            nb.add(self.menu_tab, text="  Manage Menu  ")
        nb.add(self.orders_tab, text="  Orders  ")
        nb.add(self.reports_tab, text="  Reports  ")

    def after_order(self):
        self.orders_tab.refresh()
        self.reports_tab.refresh()


if __name__ == "__main__":
    App().mainloop()
