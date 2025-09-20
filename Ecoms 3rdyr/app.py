from flask import Flask, render_template, request, redirect, url_for, session, flash
import mysql.connector
import re

app = Flask(__name__)
app.secret_key = "supersecretkey"

def get_db_connection():
    return mysql.connector.connect(
        host="localhost",      # change if your MySQL is hosted elsewhere
        user="root",           # your MySQL username
        password="",           # your MySQL password
        database="ecoms3rddb"      # your database name
    )

from flask import request

@app.route("/")
def index():
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # Get category filter from query string
    selected_category = request.args.get("category")

    # Fetch products to display
    if selected_category:
        cursor.execute("""
            SELECT p.*, u.username AS seller_name
            FROM products p
            JOIN users u ON p.user_id = u.id
            WHERE p.category = %s
        """, (selected_category,))
    else:
        cursor.execute("""
            SELECT p.*, u.username AS seller_name
            FROM products p
            JOIN users u ON p.user_id = u.id
        """)
    products = cursor.fetchall()

    # Notification logic
    has_activity = False
    if "user_id" in session:
        user_id = session["user_id"]
        if session.get("is_seller"):
            cursor.execute("""
                SELECT COUNT(*) AS cnt
                FROM orders o
                JOIN products p ON o.product_id = p.id
                WHERE p.user_id = %s
                AND o.status IN ('pending', 'approved')
                AND o.seller_notified = 0
            """, (user_id,))
            result = cursor.fetchone()
            has_activity = result["cnt"] > 0
        else:
            cursor.execute("""
                SELECT COUNT(*) AS cnt
                FROM orders
                WHERE buyer_id = %s
                AND status IN ('pending', 'approved')
                AND buyer_notified = 0
            """, (user_id,))
            result = cursor.fetchone()
            has_activity = result["cnt"] > 0

    conn.close()
    return render_template("index.html", products=products, has_activity=has_activity, selected_category=selected_category)




@app.route("/notify_seller_order/<int:order_id>", methods=["POST"])
def notify_seller_order(order_id):
    if "user_id" not in session or not session.get("is_seller"):
        flash("Unauthorized access.", "error")
        return redirect(url_for("login"))

    conn = get_db_connection()
    cursor = conn.cursor()

    # Update seller_notified safely
    cursor.execute("""
        UPDATE orders o
        JOIN products p ON o.product_id = p.id
        SET o.seller_notified = 1
        WHERE o.id = %s AND p.user_id = %s
    """, (order_id, session["user_id"]))
    
    conn.commit()
    conn.close()

    flash("You have acknowledged the order update.", "success")
    # Redirect to homepage so the notification disappears
    return redirect(url_for("index"))


@app.route("/admin/orders")
def admin_orders():
    if "user_id" not in session or session.get("role") != "admin":
        flash("Access denied. Admins only.", "error")
        return redirect(url_for("index"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    cursor.execute("""
    SELECT o.id, o.quantity, o.status, o.payment_method,
           p.name AS product_name, p.price,
           u.username AS buyer_name, v.color
    FROM orders o
    JOIN products p ON o.product_id = p.id
    JOIN users u ON o.buyer_id = u.id
    JOIN product_variants v ON o.variant_id = v.id
    WHERE o.status IN ('pending', 'approved')
    ORDER BY o.id DESC
""")
    orders = cursor.fetchall()
    conn.close()
    return render_template("admin_order.html", orders=orders)



@app.route("/admin/approve_order/<int:order_id>")
def admin_approve_order(order_id):
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    cursor.execute("UPDATE orders SET status='approved' WHERE id=%s", (order_id,))
    conn.commit()

    cursor.execute("""
        SELECT o.buyer_id, p.user_id AS seller_id
        FROM orders o
        JOIN products p ON o.product_id = p.id
        WHERE o.id=%s
    """, (order_id,))
    result = cursor.fetchone()

    if result:
        buyer_id = result["buyer_id"]
        seller_id = result["seller_id"]
        cursor.execute("UPDATE orders SET buyer_notified=1, seller_notified=1 WHERE id=%s", (order_id,))
        conn.commit()

    conn.close()
    flash("Order approved. Buyer and Seller have been notified.", "success")
    return redirect(url_for("admin_orders"))


@app.route("/admin/decline_order/<int:order_id>")
def admin_decline_order(order_id):
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    cursor.execute("UPDATE orders SET status='declined' WHERE id=%s", (order_id,))
    conn.commit()

    cursor.execute("SELECT buyer_id FROM orders WHERE id=%s", (order_id,))
    result = cursor.fetchone()
    if result:
        buyer_id = result["buyer_id"]
        cursor.execute("UPDATE orders SET buyer_notified=1 WHERE id=%s", (order_id,))
        conn.commit()

    conn.close()
    flash("Order declined. Buyer has been notified.", "error")
    return redirect(url_for("admin_orders"))


# This route could be triggered when seller marks an order as delivered
@app.route("/order/deliver/<int:order_id>")
def deliver_order(order_id):
    conn = get_db_connection()
    cursor = conn.cursor()

    # Fetch order
    cursor.execute("SELECT variant_id, quantity FROM orders WHERE id=%s", (order_id,))
    order = cursor.fetchone()
    if not order:
        flash("Order not found.", "error")
        conn.close()
        return redirect(url_for("seller_dashboard"))

    variant_id, quantity = order

    # Reduce stock
    cursor.execute("UPDATE product_variants SET stock = stock - %s WHERE id=%s", (quantity, variant_id))

    # Update order status
    cursor.execute("UPDATE orders SET status='delivered' WHERE id=%s", (order_id,))
    conn.commit()
    conn.close()
    flash("Order delivered and stock updated.", "success")
    return redirect(url_for("seller_dashboard"))

@app.route("/seller/orders")
def seller_orders():
    if "user_id" not in session or not session.get("is_seller"):
        flash("Please login as a seller to view your orders.", "error")
        return redirect(url_for("login"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    cursor.execute("""
        SELECT 
            o.id AS order_id,
            u.username AS buyer_name,
            p.name AS product_name,
            v.color,
            o.quantity,
            o.seller_notified,
            o.status,
            p.price
        FROM orders o
        JOIN products p ON o.product_id = p.id
        JOIN product_variants v ON o.variant_id = v.id
        JOIN users u ON o.buyer_id = u.id
        WHERE p.user_id = %s
        AND o.status IN ('pending', 'approved')
        ORDER BY o.id DESC
    """, (session["user_id"],))

    orders = cursor.fetchall()
    conn.close()

    return render_template("seller_order.html", orders=orders)


@app.route("/seller_deliver_order/<int:order_id>")
def seller_deliver_order(order_id):
    if "user_id" not in session or not session.get("is_seller"):
        flash("Access denied.", "error")
        return redirect(url_for("login"))

    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT product_id, variant_id, quantity FROM orders WHERE id=%s", (order_id,))
    order = cursor.fetchone()
    if not order:
        flash("Order not found.", "error")
        conn.close()
        return redirect(url_for("seller_orders"))

    product_id, variant_id, quantity = order

    cursor.execute("UPDATE product_variants SET stock = stock - %s WHERE id=%s", (quantity, variant_id))
    cursor.execute("UPDATE orders SET status='Out for Delivery' WHERE id=%s", (order_id,))
    conn.commit()
    conn.close()

    flash(f"Order #{order_id} marked as Out for Delivery.", "success")
    return redirect(url_for("seller_orders"))


@app.route("/add_to_cart/<int:product_id>/<int:variant_id>", methods=["POST"])
def add_to_cart(product_id, variant_id):
    if "user_id" not in session:
        flash("Please login to add items to your cart.", "error")
        return redirect(url_for("login"))

    quantity = int(request.form.get("quantity", 1))
    conn = get_db_connection()
    cursor = conn.cursor()

    # Check stock
    cursor.execute("SELECT stock FROM product_variants WHERE id=%s", (variant_id,))
    variant = cursor.fetchone()
    if not variant or variant[0] < quantity:
        flash("Not enough stock.", "error")
        conn.close()
        return redirect(url_for("product_detail", product_id=product_id))

    # Insert or update cart (using user_id)
    cursor.execute("""
        INSERT INTO cart (user_id, product_id, variant_id, quantity)
        VALUES (%s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE quantity = quantity + VALUES(quantity)
    """, (session["user_id"], product_id, variant_id, quantity))

    conn.commit()
    conn.close()
    flash("Added to cart.", "success")
    return redirect(url_for("product_detail", product_id=product_id))

@app.route("/checkout", methods=["POST"])
def checkout():
    if "user_id" not in session:
        flash("Please login to checkout.", "error")
        return redirect(url_for("login"))

    cart_ids = request.form.getlist("cart_ids")
    quantities = request.form.getlist("quantities")
    if not cart_ids:
        flash("No items selected for checkout.", "error")
        return redirect(url_for("cart"))

    qty_dict = {int(cid): int(qty) for cid, qty in zip(cart_ids, quantities)}

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    format_strings = ','.join(['%s'] * len(cart_ids))
    cursor.execute(f"""
        SELECT c.id AS cart_id, c.quantity, p.id AS product_id, p.name AS product_name, p.price,
               v.id AS variant_id, v.color, v.stock
        FROM cart c
        JOIN products p ON c.product_id = p.id
        JOIN product_variants v ON c.variant_id = v.id
        WHERE c.user_id=%s AND c.id IN ({format_strings})
    """, [session["user_id"]] + cart_ids)

    items = cursor.fetchall()
    conn.close()

    # Use user-updated quantities
    for item in items:
        if item['cart_id'] in qty_dict:
            item['quantity'] = qty_dict[item['cart_id']]

    if not items:
        flash("Selected items not found.", "error")
        return redirect(url_for("cart"))

    return render_template("checkout.html", items=items)

@app.route("/my_orders")
def my_orders():
    if "user_id" not in session:
        flash("Please login to view your orders.", "error")
        return redirect(url_for("login"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # Only show orders that are NOT declined
    cursor.execute("""
    SELECT o.id, p.name AS product_name, p.price, v.color, p.image_url,
           o.quantity, o.payment_method, o.status, o.buyer_notified
    FROM orders o
    JOIN products p ON o.product_id = p.id
    JOIN product_variants v ON o.variant_id = v.id
    WHERE o.buyer_id = %s AND o.status IN ('pending', 'approved')
    ORDER BY o.id DESC
""", (session["user_id"],))

    orders = cursor.fetchall()
    conn.close()

    return render_template("my_orders.html", orders=orders)



@app.route("/notify_order/<int:order_id>", methods=["POST"])
def notify_order(order_id):
    if "user_id" not in session:
        flash("Please login first.", "error")
        return redirect(url_for("login"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # Mark this order as notified
    cursor.execute("UPDATE orders SET buyer_notified = 1 WHERE id = %s AND buyer_id = %s",
                   (order_id, session["user_id"]))
    conn.commit()
    conn.close()

    flash("You have acknowledged the order update.", "success")
    return redirect(url_for("index"))



@app.route("/complete_payment", methods=["POST"])
def complete_payment():
    if "user_id" not in session:
        flash("Please login to complete payment.", "error")
        return redirect(url_for("login"))

    cart_ids = request.form.getlist("cart_ids")
    quantities = request.form.getlist("quantities")
    payment_method = request.form.get("payment_method")
    if not cart_ids or not payment_method:
        flash("Incomplete checkout data.", "error")
        return redirect(url_for("cart"))

    qty_dict = {int(cid): int(qty) for cid, qty in zip(cart_ids, quantities)}

    conn = get_db_connection()
    cursor = conn.cursor()

    # Insert orders but DO NOT reduce stock yet
    for cart_id in cart_ids:
        qty = qty_dict[int(cart_id)]
        cursor.execute("""
            SELECT product_id, variant_id FROM cart WHERE id=%s AND user_id=%s
        """, (cart_id, session["user_id"]))
        row = cursor.fetchone()
        if not row:
            continue

        product_id, variant_id = row
        cursor.execute("""
            INSERT INTO orders (buyer_id, product_id, variant_id, quantity, payment_method, status)
            VALUES (%s, %s, %s, %s, %s, %s)
        """, (session["user_id"], product_id, variant_id, qty, payment_method, "Pending"))

        # ✅ Remove the item from cart
        cursor.execute("DELETE FROM cart WHERE id=%s AND user_id=%s", (cart_id, session["user_id"]))

    conn.commit()
    conn.close()

    flash("Payment information submitted! Admin will verify your payment.", "success")
    return redirect(url_for("index"))


@app.route("/order_now/<int:product_id>/<int:variant_id>", methods=["POST"])
def order_now(product_id, variant_id):
    if "user_id" not in session:
        flash("Please login to order.", "error")
        return redirect(url_for("login"))

    quantity = int(request.form.get("quantity", 1))
    conn = get_db_connection()
    cursor = conn.cursor()

    # Check stock
    cursor.execute("SELECT stock FROM product_variants WHERE id=%s", (variant_id,))
    variant = cursor.fetchone()
    if not variant or variant[0] < quantity:
        flash("Not enough stock.", "error")
        conn.close()
        return redirect(url_for("product_detail", product_id=product_id))

    # Create order
    cursor.execute("""
        INSERT INTO orders (buyer_id, product_id, variant_id, quantity)
        VALUES (%s, %s, %s, %s)
    """, (session["user_id"], product_id, variant_id, quantity))

    conn.commit()
    conn.close()
    flash("Order placed successfully!", "success")
    return redirect(url_for("checkout", order_id=cursor.lastrowid))


@app.route("/cart")
def cart():
    if "user_id" not in session:
        flash("Please login to view your cart.", "error")
        return redirect(url_for("login"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    cursor.execute("""
        SELECT c.id as cart_id, c.quantity, p.name, p.price, v.color, v.stock, v.image_url
        FROM cart c
        JOIN products p ON c.product_id = p.id
        JOIN product_variants v ON c.variant_id = v.id
        WHERE c.user_id=%s
    """, (session["user_id"],))
    items = cursor.fetchall()
    conn.close()

    return render_template("cart.html", items=items)


@app.route("/remove_from_cart/<int:cart_id>")
def remove_from_cart(cart_id):
    if "user_id" not in session:
        flash("Please login first.", "error")
        return redirect(url_for("login"))

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM cart WHERE id=%s AND user_id=%s", (cart_id, session["user_id"]))
    conn.commit()
    conn.close()

    flash("Item removed from cart.", "info")
    return redirect(url_for("cart"))


@app.route("/send_message/<int:product_id>/<int:seller_id>", methods=["POST"])
def send_message(product_id, seller_id):
    if "user_id" not in session:
        flash("Please login to send messages.", "error")
        return redirect(url_for("login"))

    message = request.form["message"]
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("""
        INSERT INTO messages (product_id, sender_id, receiver_id, message)
        VALUES (%s, %s, %s, %s)
    """, (product_id, session["user_id"], seller_id, message))
    conn.commit()
    conn.close()

    flash("Message sent to seller!", "success")
    return redirect(url_for("product_detail", product_id=product_id))

@app.route("/product/<int:product_id>")
def product_detail(product_id):
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # Fetch main product info
    cursor.execute("""
        SELECT p.*, u.username, u.id as seller_id
        FROM products p
        JOIN users u ON p.user_id = u.id
        WHERE p.id = %s
    """, (product_id,))
    product = cursor.fetchone()

    if not product:
        conn.close()
        flash("Product not found.", "error")
        return redirect(url_for("index"))

    # Fetch variants for this product
    cursor.execute("""
        SELECT id, color, stock, image_url
        FROM product_variants
        WHERE product_id = %s
    """, (product_id,))
    variants = cursor.fetchall()

    conn.close()

    return render_template("product_detail.html", product=product, variants=variants)


@app.route("/chat/<int:product_id>/<int:other_user_id>", methods=["GET", "POST"])
def chat(product_id, other_user_id):
    if "user_id" not in session:
        flash("Please login to access chat.", "error")
        return redirect(url_for("login"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # Get product info
    cursor.execute("SELECT * FROM products WHERE id=%s", (product_id,))
    product = cursor.fetchone()

    # Fetch conversation between logged in user and other user
    cursor.execute("""
        SELECT m.*, u.username AS sender_name
        FROM messages m
        JOIN users u ON m.sender_id = u.id
        WHERE m.product_id=%s 
          AND ((m.sender_id=%s AND m.receiver_id=%s) OR (m.sender_id=%s AND m.receiver_id=%s))
        ORDER BY m.created_at ASC
    """, (product_id, session["user_id"], other_user_id, other_user_id, session["user_id"]))
    messages = cursor.fetchall()

    if request.method == "POST":
        msg = request.form["message"]
        cursor.execute("""
            INSERT INTO messages (product_id, sender_id, receiver_id, message)
            VALUES (%s, %s, %s, %s)
        """, (product_id, session["user_id"], other_user_id, msg))
        conn.commit()
        return redirect(url_for("chat", product_id=product_id, other_user_id=other_user_id))

    conn.close()
    return render_template("chat.html", product=product, messages=messages, other_user_id=other_user_id)




@app.route("/seller_dashboard")
def seller_dashboard():
    if "user_id" not in session or not session.get("is_seller"):
        flash("You must be a seller to access this page.", "error")
        return redirect(url_for("index"))

    selected_category = request.args.get("category")  # from dropdown
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # Fetch seller products
    if selected_category:
        cursor.execute(
            "SELECT * FROM products WHERE user_id=%s AND category=%s ORDER BY name",
            (session["user_id"], selected_category)
        )
    else:
        cursor.execute(
            "SELECT * FROM products WHERE user_id=%s ORDER BY category, name",
            (session["user_id"],)
        )
    products = cursor.fetchall()

    # Fetch product variants and track out-of-stock products
    out_of_stock_products = []
    for product in products:
        cursor.execute(
            "SELECT * FROM product_variants WHERE product_id=%s",
            (product["id"],)
        )
        variants = cursor.fetchall()
        product["variants"] = variants

        # Check if any variant is out of stock
        for v in variants:
            if v["stock"] <= 0:
                out_of_stock_products.append(product["id"])
                break  # Only need one variant out of stock to notify

    # Fetch customer chats
    cursor.execute("""
        SELECT m.sender_id AS buyer_id, u.username AS buyer_name,
               m.product_id, p.name AS product_name,
               m.message AS last_message, m.created_at AS last_time
        FROM messages m
        JOIN users u ON m.sender_id = u.id
        JOIN products p ON m.product_id = p.id
        WHERE m.receiver_id = %s
        AND m.id = (
            SELECT MAX(id) FROM messages 
            WHERE sender_id = m.sender_id 
              AND product_id = m.product_id
              AND receiver_id = %s
        )
        ORDER BY m.created_at DESC
    """, (session["user_id"], session["user_id"]))
    chats = cursor.fetchall()

    conn.close()
    return render_template("seller_dashboard.html",
                           products=products,
                           chats=chats,
                           selected_category=selected_category,
                           out_of_stock_products=out_of_stock_products)





@app.route("/add_product", methods=["GET", "POST"])
def add_product():
    if "user_id" not in session or not session.get("is_seller"):
        flash("You must be a seller to add products.", "error")
        return redirect(url_for("index"))

    if request.method == "POST":
        name = request.form["name"]
        description = request.form["description"]
        price = request.form["price"]
        category = request.form["category"]

        variant_colors = request.form.getlist("variant_color[]")
        variant_stocks = request.form.getlist("variant_stock[]")
        variant_images = request.form.getlist("variant_image[]")

        conn = get_db_connection()
        cursor = conn.cursor()

        # Insert main product
        cursor.execute(
            "INSERT INTO products (user_id, name, description, price, category) VALUES (%s,%s,%s,%s,%s)",
            (session["user_id"], name, description, price, category)
        )
        product_id = cursor.lastrowid

        # Insert variants
        for color, stock, image in zip(variant_colors, variant_stocks, variant_images):
            cursor.execute(
                "INSERT INTO product_variants (product_id, color, stock, image_url) VALUES (%s,%s,%s,%s)",
                (product_id, color, stock, image)
            )

        conn.commit()
        conn.close()

        flash("Product added successfully!", "success")
        return redirect(url_for("seller_dashboard"))

    return render_template("add_product.html")


@app.route("/seller/edit_product/<int:product_id>", methods=["GET", "POST"])
def edit_product(product_id):
    if "user_id" not in session or not session.get("is_seller"):
        flash("Only sellers can edit products.", "error")
        return redirect(url_for("index"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # Get main product
    cursor.execute("SELECT * FROM products WHERE id=%s AND user_id=%s", (product_id, session["user_id"]))
    product = cursor.fetchone()

    if not product:
        conn.close()
        flash("Product not found or not yours.", "error")
        return redirect(url_for("seller_dashboard"))

    # Get product variants
    cursor.execute("SELECT * FROM product_variants WHERE product_id=%s", (product_id,))
    variants = cursor.fetchall()

    if request.method == "POST":
        name = request.form["name"]
        description = request.form["description"]
        price = request.form["price"]
        category = request.form["category"]

        variant_ids = request.form.getlist("variant_id[]")  # hidden input in form for existing variants
        variant_colors = request.form.getlist("variant_color[]")
        variant_stocks = request.form.getlist("variant_stock[]")
        variant_images = request.form.getlist("variant_image[]")

        # Update main product
        cursor.execute("""
            UPDATE products
            SET name=%s, description=%s, price=%s, category=%s
            WHERE id=%s AND user_id=%s
        """, (name, description, price, category, product_id, session["user_id"]))

        # Update each variant
        for vid, color, stock, image in zip(variant_ids, variant_colors, variant_stocks, variant_images):
            cursor.execute("""
                UPDATE product_variants
                SET color=%s, stock=%s, image_url=%s
                WHERE id=%s AND product_id=%s
            """, (color, stock, image, vid, product_id))

        conn.commit()
        conn.close()

        flash("Product updated successfully!", "success")
        return redirect(url_for("seller_dashboard"))

    conn.close()
    return render_template("edit_product.html", product=product, variants=variants)


@app.route("/seller/delete_product/<int:product_id>")
def delete_product(product_id):
    if "user_id" not in session or not session.get("is_seller"):
        flash("Only sellers can delete products.", "error")
        return redirect(url_for("index"))

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM products WHERE id=%s AND user_id=%s", (product_id, session["user_id"]))
    conn.commit()
    conn.close()

    flash("Product deleted successfully!", "success")
    return redirect(url_for("seller_dashboard"))



@app.route("/apply_seller", methods=["GET", "POST"])
def apply_seller():
    if "user_id" not in session or session.get("role") != "user":
        flash("Only normal users can apply to become sellers.", "error")
        return redirect(url_for("index"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # Fetch current user info
    cursor.execute("SELECT * FROM users WHERE id=%s", (session["user_id"],))
    user = cursor.fetchone()

    # ✅ Check if profile info is complete
    if not user["email"] or not user["address"] or not user["phone"]:
        conn.close()
        flash("Please complete your profile (email, address, phone) before applying as a seller.", "error")
        return redirect(url_for("profile"))

    if request.method == "POST":
        email = request.form["email"]
        address = request.form["address"]
        phone = request.form["phone"]
        store_name = request.form["store_name"]
        product_genre = request.form["product_genre"]

        # Insert new seller application
        cursor.execute("""
            INSERT INTO seller_applications 
            (user_id, email, address, phone, store_name, product_genre, status)
            VALUES (%s, %s, %s, %s, %s, %s, 'pending')
        """, (session["user_id"], email, address, phone, store_name, product_genre))
        conn.commit()
        conn.close()

        flash("Your application has been submitted. Please wait for admin approval.", "success")
        return redirect(url_for("profile"))

    conn.close()
    return render_template("apply_seller.html", user=user)

@app.route("/admin_dashboard")
def admin_dashboard():
    if "user_id" not in session or session.get("role") != "admin":
        flash("Access denied. Admins only.", "error")
        return redirect(url_for("index"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # Fetch seller applications
    cursor.execute("""
        SELECT sa.id, u.username, u.email, sa.store_name, sa.product_genre, sa.status
        FROM seller_applications sa
        JOIN users u ON sa.user_id = u.id
    """)
    applications = cursor.fetchall()
    conn.close()

    return render_template("admin_dashboard.html", applications=applications)


@app.route("/admin/approve/<int:app_id>")
def approve_seller(app_id):
    if "user_id" not in session or session.get("role") != "admin":
        flash("Access denied. Admins only.", "error")
        return redirect(url_for("index"))

    conn = get_db_connection()
    cursor = conn.cursor()

    # Get user_id of the application
    cursor.execute("SELECT user_id FROM seller_applications WHERE id=%s", (app_id,))
    app = cursor.fetchone()

    if app:
        user_id = app[0]
        cursor.execute("UPDATE users SET is_seller=1 WHERE id=%s", (user_id,))
        cursor.execute("UPDATE seller_applications SET status='approved' WHERE id=%s", (app_id,))
        conn.commit()
        flash("Seller approved successfully!", "success")
    else:
        flash("Application not found.", "error")

    conn.close()
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/reject/<int:app_id>")
def reject_seller(app_id):
    if "user_id" not in session or session.get("role") != "admin":
        flash("Access denied. Admins only.", "error")
        return redirect(url_for("index"))

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE seller_applications SET status='rejected' WHERE id=%s", (app_id,))
    conn.commit()
    conn.close()
    flash("Seller application rejected.", "info")
    return redirect(url_for("admin_dashboard"))

@app.route("/profile", methods=["GET", "POST"])
def profile():
    if "user_id" not in session:
        flash("Please log in to access profile.", "error")
        return redirect(url_for("login"))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # Fetch user data
    cursor.execute("SELECT * FROM users WHERE id = %s", (session["user_id"],))
    user = cursor.fetchone()

    # Check for pending application
    cursor.execute("SELECT id FROM seller_applications WHERE user_id=%s AND status='pending'", (session["user_id"],))
    pending = cursor.fetchone()
    if pending:
        user["has_pending_app"] = True

    if request.method == "POST":
        if "update_info" in request.form:
            email = request.form["email"]
            address = request.form["address"]
            phone = request.form["phone"]
            cursor.execute(
                "UPDATE users SET email=%s, address=%s, phone=%s WHERE id=%s",
                (email, address, phone, session["user_id"])
            )
            conn.commit()
            flash("Profile updated!", "success")

        elif "change_password" in request.form:
            new_password = request.form["new_password"]
            cursor.execute(
                "UPDATE users SET password=%s WHERE id=%s",
                (new_password, session["user_id"])
            )
            conn.commit()
            flash("Password changed successfully!", "success")

        return redirect(url_for("profile"))

    conn.close()
    return render_template("profile.html", user=user)


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form["username"]
        password = request.form["password"]

        # Server-side password validation
        errors = []
        if len(password) < 7:
            errors.append("Password must be at least 7 characters.")
        if not re.search(r"[A-Z]", password):
            errors.append("Password must contain at least one uppercase letter.")
        if not re.search(r"\d", password):
            errors.append("Password must contain at least one number.")
        # Optional: check for special character
        # if not re.search(r"[!@#$%^&*(),.?\":{}|<>]", password):
        #     errors.append("Password must contain at least one special character.")

        if errors:
            for err in errors:
                flash(err, "error")
            return redirect(url_for("register"))

        conn = get_db_connection()
        cursor = conn.cursor()
        try:
            cursor.execute("INSERT INTO users (username, password) VALUES (%s, %s)", (username, password))
            conn.commit()
            flash("Registration successful! Please login.", "success")
            return redirect(url_for("login"))
        except mysql.connector.IntegrityError:
            # This usually happens if username already exists
            flash("Username already exists!", "error")
        finally:
            conn.close()

    return render_template("register.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form["username"]
        password = request.form["password"]

        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM users WHERE username=%s AND password=%s", (username, password))
        user = cursor.fetchone()
        conn.close()

        if user:
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["is_seller"] = user["is_seller"]  # ✅ add this line
            session["role"] = user["role"]  # store role in session


            flash("Login successful!", "success")

            if user["role"] == "admin":
                return redirect(url_for("admin_dashboard"))
            else:
                return redirect(url_for("index"))
        else:
            flash("Invalid username or password.", "error")

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out successfully.", "info")
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run(debug=True)
