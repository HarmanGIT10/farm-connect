from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify
from pymongo import MongoClient
from werkzeug.utils import secure_filename
import os
from dotenv import load_dotenv
from datetime import datetime
from bson import ObjectId
import stripe
import google.generativeai as genai
load_dotenv()
ADMIN_EMAIL = "admin@farmconnect.com"
# --- STRIPE CONFIGURATION ---
# Load keys from .env file
stripe.api_key = os.getenv("STRIPE_SECRET_KEY")
STRIPE_PUBLISHABLE_KEY = os.getenv("STRIPE_PUBLISHABLE_KEY")

# Safety check to ensure keys are loaded
if not stripe.api_key or not STRIPE_PUBLISHABLE_KEY:
    print("⚠️  WARNING: Stripe Keys are missing in .env file!")

app = Flask(__name__)
app.secret_key = "farmconnect_genz_secret_key"

# --- DATABASE CONNECTION ---
client = MongoClient("mongodb://localhost:27017/")
db = client["farmconnect_db"]

# Collections
users = db["users"]
items = db["items"]       # Market listings
posts = db["posts"]       # Social Community
bids = db["bids"]         # Auction bids
chats = db["chats"]       # Chat Messages
orders = db["orders"]     # Order history

# --- CONFIGURATION ---
UPLOAD_FOLDER = os.path.join("static", "uploads")
if not os.path.exists(UPLOAD_FOLDER):
    os.makedirs(UPLOAD_FOLDER)
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp"}

# --- HELPERS ---
def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS

def time_ago(timestamp):
    if isinstance(timestamp, str): return timestamp 
    now = datetime.now()
    diff = now - timestamp
    seconds = diff.total_seconds()
    if seconds < 60: return "Just now"
    if seconds < 3600: return f"{int(seconds // 60)}m ago"
    if seconds < 86400: return f"{int(seconds // 3600)}h ago"
    return f"{int(seconds // 86400)}d ago"

app.jinja_env.globals.update(time_ago=time_ago)

# ==========================================
# AUTH ROUTES
# ==========================================
@app.route("/", methods=["GET", "POST"])
def auth():
    # If already logged in, redirect to appropriate dashboard
    if "user" in session: 
        if session["user"]["email"] == "admin@farmconnect.com":
            return redirect(url_for("admin_dashboard"))
        return redirect(url_for("dashboard"))
    
    if request.method == "POST":
        action = request.form.get("action")
        email = request.form.get("email")
        password = request.form.get("password")

        if action == "signup":
            if users.find_one({"email": email}):
                flash("Email already exists!", "warning")
            else:
                users.insert_one({
                    "name": request.form.get("name"),
                    "email": email,
                    "password": password,
                    "phone": "+91" + request.form.get("phone"),
                    "joined_at": datetime.now(),
                    "bio": "New to FarmConnect!",
                    "avatar": "default_avatar.png"
                })
                flash("Account created! Login to vibe.", "success")
        
        elif action == "login":
            user = users.find_one({"email": email})
            if user and user["password"] == password:
                
                # Create Session (Includes Avatar fix)
                session["user"] = {
                    "id": str(user["_id"]), 
                    "name": user["name"], 
                    "email": user["email"],
                    "avatar": user.get("avatar", "default_avatar.png") 
                }
                
                # --- ADMIN REDIRECT LOGIC ---
                if user["email"] == "admin@farmconnect.com":
                    return redirect(url_for("admin_dashboard"))
                # ----------------------------

                return redirect(url_for("dashboard"))
            flash("Invalid credentials.", "danger")
            
    return render_template("auth.html")

@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out successfully.", "info")
    return redirect(url_for("auth"))

# ==========================================
# MAIN DASHBOARD
# ==========================================
@app.route("/dashboard")
def dashboard():
    if "user" not in session: return redirect(url_for("auth"))
    
    # 1. GET BEST POSTS (Sorted by number of likes)
    # We fetch recent 50 posts and find the top 3 with most likes using Python
    all_recent_posts = list(posts.find().sort("created_at", -1).limit(50))
    trending_posts = sorted(all_recent_posts, key=lambda x: len(x.get('likes', [])), reverse=True)[:3]
    
    # 2. GET BEST PRODUCTS (Active & Recent)
    # Fetch 4 newest active items
    recent_items = list(items.find({"status": "active"}).sort("_id", -1).limit(4))
    
    return render_template("dashboard_home.html", 
                           user=session["user"], 
                           posts=trending_posts, 
                           items=recent_items)

# ==========================================
# PROFILE PAGE
# ==========================================
# ==========================================
# PROFILE PAGE (Fixed for Old Users)
# ==========================================
@app.route("/dashboard/profile", methods=["GET", "POST"])
def dashboard_profile():
    if "user" not in session: return redirect(url_for("auth"))
    
    user_id = session["user"]["id"]
    profile_user = users.find_one({"_id": ObjectId(user_id)})

    # --- SAFETY CHECK (Must be indented like this) ---
    # This runs EVERY time you load the page, preventing the error.
    if "avatar" not in profile_user or not profile_user["avatar"]:
        profile_user["avatar"] = "default_avatar.png"
        # Optional: Save this fix to the database permanently
        users.update_one({"_id": ObjectId(user_id)}, {"$set": {"avatar": "default_avatar.png"}})

    if request.method == "POST":
        if "avatar" in request.files:
            file = request.files["avatar"]
            if file and allowed_file(file.filename):
                fname = secure_filename(file.filename)
                file.save(os.path.join(app.config["UPLOAD_FOLDER"], fname))
                
                users.update_one({"_id": ObjectId(user_id)}, {"$set": {"avatar": fname}})
                profile_user["avatar"] = fname
                session["user"]["avatar"] = fname
        
        users.update_one({"_id": ObjectId(user_id)}, {
            "$set": {
                "name": request.form.get("name"),
                "bio": request.form.get("bio"),
                "phone": request.form.get("phone")
            }
        })
        session["user"]["name"] = request.form.get("name")
        return redirect(url_for("dashboard_profile"))

    # Stats Calculation
    sales_count = orders.count_documents({"seller_email": profile_user["email"]})
    buys_count = orders.count_documents({"buyer_email": profile_user["email"]})
    listings_count = items.count_documents({"user_email": profile_user["email"]})
    user_posts = list(posts.find({"email": profile_user["email"]}).sort("_id", -1))

    return render_template("dashboard_profile.html", 
                           profile=profile_user, 
                           is_me=True, 
                           stats={"sales": sales_count, "buys": buys_count, "listings": listings_count},
                           posts=user_posts,
                           user=session["user"])
# ==========================================
# MARKETPLACE / SHOP
# ==========================================
@app.route("/dashboard/shop", methods=["GET", "POST"])
def dashboard_shop():
    if "user" not in session: return redirect(url_for("auth"))

    # --- UPLOAD ITEM LOGIC ---
    if request.method == "POST":
        files = request.files.getlist("photos")
        saved_filenames = []
        
        for file in files:
            if file and allowed_file(file.filename):
                filename = secure_filename(file.filename)
                filename = datetime.now().strftime("%Y%m%d%H%M%S") + "_" + filename
                file.save(os.path.join(app.config["UPLOAD_FOLDER"], filename))
                saved_filenames.append(filename)

        listing_type = request.form.get("type", "fixed") 
        price = int(request.form.get("price"))
        
        items.insert_one({
            "user": session["user"]["name"],
            "user_email": session["user"]["email"],
            "name": request.form.get("name"),
            "description": request.form.get("description"),
            "price": price,
            "quantity": request.form.get("quantity"),
            "location": request.form.get("location"),
            "type": listing_type,
            "photos": saved_filenames,
            "photo": saved_filenames[0] if saved_filenames else "", 
            "status": "active", 
            "payment_status": "n/a",
            "created_at": datetime.now(),
            "highest_bid": price if listing_type == 'auction' else 0
        })
        flash("Item listed successfully!", "success")
        return redirect(url_for("dashboard_shop"))

    # --- FETCH ITEMS (VISIBILITY FIX) ---
    query = request.args.get("search")
    email = session["user"]["email"]
    
    # Show items that are Active OR Sold (but pending payment for the winner)
    filter_criteria = {
        "$or": [
            {"status": "active"},
            {
                "status": "sold",
                "payment_status": "pending",
                "$or": [
                    {"winner": email},      # Buyer sees it to Pay
                    {"user_email": email}   # Seller sees it to Wait
                ]
            }
        ]
    }
    
    if query:
        filter_criteria["name"] = {"$regex": query, "$options": "i"}

    market_items = list(items.find(filter_criteria).sort("_id", -1))
    return render_template("dashboard_shop.html", items=market_items, user=session["user"])

# --- PRODUCT DETAIL PAGE ---
@app.route("/product/<item_id>")
def product_details(item_id):
    if "user" not in session: return redirect(url_for("auth"))
    
    try:
        item = items.find_one({"_id": ObjectId(item_id)})
    except:
        return redirect(url_for("dashboard_shop"))
        
    if not item: return redirect(url_for("dashboard_shop"))
    return render_template("product_details.html", item=item, user=session["user"])

# ==========================================
# BUYING & BIDDING ACTIONS
# ==========================================

# 1. BUY NOW (Fixed Price) -> Redirects to Checkout
@app.route("/buy_now/<item_id>")
def buy_now(item_id):
    if "user" not in session: return redirect(url_for("auth"))
    
    try:
        oid = ObjectId(item_id)
    except:
        return redirect(url_for("dashboard_shop"))

    item = items.find_one({"_id": oid})
    if not item: return redirect(url_for("dashboard_shop"))
    
    # Mark as Sold pending payment
    items.update_one({"_id": oid}, {
        "$set": {
            "status": "sold",
            "payment_status": "pending",
            "winner": session["user"]["email"],
            "final_price": item["price"]
        }
    })
    
    # Redirect directly to checkout
    return redirect(url_for("checkout", item_id=item_id))

# 2. PLACE BID
@app.route("/bid", methods=["POST"])
def place_bid():
    if "user" not in session: return redirect(url_for("auth"))
    item_id = request.form.get("item_id")
    amount = int(request.form.get("amount"))
    item = items.find_one({"_id": ObjectId(item_id)})
    
    if amount > item.get("highest_bid", 0):
        bids.insert_one({
            "item_id": item_id,
            "bidder": session["user"]["name"],
            "amount": amount,
            "time": datetime.now(),
            "email": session["user"]["email"] # Save for history
        })
        
        # KEY FIX: Save the email of the bidder on the ITEM
        items.update_one({"_id": ObjectId(item_id)}, {
            "$set": {
                "highest_bid": amount,
                "highest_bidder_email": session["user"]["email"] 
            }
        })
        
        flash("Bid Placed Successfully!", "success")
    else:
        flash("Bid must be higher than current price!", "danger")
    return redirect(url_for("product_details", item_id=item_id))

# 3. ACCEPT BID
@app.route("/accept_bid", methods=["POST"])
def accept_bid():
    if "user" not in session: return redirect(url_for("auth"))
    
    item_id = request.form.get("item_id")
    
    # 1. Fetch the item from DB
    item = items.find_one({"_id": ObjectId(item_id)})
    if not item:
        flash("Item not found.", "danger")
        return redirect(url_for("dashboard_shop"))
    
    # 2. Get the winner (Fallback logic)
    winner_email = item.get("highest_bidder_email")
    if not winner_email:
        winner_email = request.form.get("bidder_email")

    if not winner_email:
        flash("Error: No bidder found to sell to.", "danger")
        return redirect(url_for("product_details", item_id=item_id))

    # 3. Get the price (SAFE FIX: use DB value if form is empty)
    final_price = request.form.get("amount")
    if not final_price:
        final_price = item.get("highest_bid", 0) # Fallback to DB value
    
    # 4. Update the database
    items.update_one({"_id": ObjectId(item_id)}, {
        "$set": {
            "status": "sold",
            "payment_status": "pending", 
            "winner": winner_email,
            "final_price": int(final_price)
        }
    })
    
    flash("Deal Sealed! Buyer has been notified to pay.", "success")
    return redirect(url_for("product_details", item_id=item_id))

# ==========================================
# PAYMENTS (CHECKOUT FLOW)
# ==========================================

# 1. Checkout Page (Confirmation)


# 2. Confirm Payment (Finalize)
@app.route("/confirm_payment/<item_id>", methods=["POST"])
def confirm_payment(item_id):
    if "user" not in session: return redirect(url_for("auth"))
    
    item = items.find_one({"_id": ObjectId(item_id)})
    
    # Create Order
    orders.insert_one({
        "item_id": item_id,
        "item_name": item["name"],
        "price": item.get("final_price", item["price"]),
        "buyer_email": session["user"]["email"],
        "seller_email": item["user_email"],
        "date": datetime.now().strftime("%Y-%m-%d"),
        "status": "Paid Online",
        "photo": item.get("photo", "")
    })

    # Remove from Shop (Status: Completed)
    items.update_one({"_id": ObjectId(item_id)}, {
        "$set": {
            "payment_status": "paid",
            "status": "completed" 
        }
    })

    flash("Payment Successful! Receipt Generated.", "success")
    return redirect(url_for("my_orders"))

@app.route("/my_orders")
def my_orders():
    if "user" not in session: return redirect(url_for("auth"))
    
    email = session["user"]["email"]

    # 1. PENDING PAYMENTS (Won Auctions / Reserved Items)
    pending_items = list(items.find({
        "winner": email,
        "status": "sold",
        "payment_status": "pending"
    }).sort("_id", -1))

    # 2. COMPLETED PURCHASES (History)
    my_purchases = list(orders.find({"buyer_email": email}).sort("_id", -1))

    # 3. MY SALES (History)
    my_sales = list(orders.find({"seller_email": email}).sort("_id", -1))

    return render_template("my_orders.html", 
                           pending=pending_items, 
                           purchases=my_purchases, 
                           sales=my_sales, 
                           user=session["user"])

# ==========================================
# CHAT SYSTEM (Dynamic Inbox)
# ==========================================

# 1. Simple Item Chat (Redirects to Dynamic)
@app.route("/chat/<item_id>", methods=["GET", "POST"])
def item_chat(item_id):
    if "user" not in session: return redirect(url_for("auth"))
    try:
        oid = ObjectId(item_id)
        item = items.find_one({"_id": oid})
        if item:
            # If I am owner, go to inbox. If I am buyer, chat with owner.
            target = item['user_email']
            if target == session["user"]["email"]:
                return redirect(url_for("my_chats"))
            return redirect(url_for('chat_detail', item_id=item_id, partner_email=target))
    except:
        pass
    return redirect(url_for("dashboard_shop"))

# 2. Inbox (List of Conversations)
# --- INBOX (Where Seller sees Buyers) ---
@app.route("/messages")
def my_chats():
    if "user" not in session: return redirect(url_for("auth"))
    
    my_email = session["user"]["email"]
    
    # Get all messages where I am the Sender OR Receiver
    all_msgs = list(chats.find({
        "$or": [{"sender_email": my_email}, {"receiver_email": my_email}]
    }).sort("time_iso", -1))

    conversations = {}
    for msg in all_msgs:
        # LOGIC FIX:
        # If I sent it, the partner is the Receiver.
        # If I received it, the partner is the Sender.
        if msg["sender_email"] == my_email:
            partner = msg["receiver_email"]
            partner_name = msg["receiver_name"]
        else:
            partner = msg["sender_email"]
            partner_name = msg["sender_name"]
        
        # Unique ID for this conversation
        conv_key = f"{msg['item_id']}_{partner}"
        
        if conv_key not in conversations:
            item = items.find_one({"_id": ObjectId(msg["item_id"])})
            item_name = item["name"] if item else "Unknown Item"
            item_img = item["photos"][0] if item and item.get("photos") else ""

            conversations[conv_key] = {
                "item_id": msg["item_id"],
                "item_name": item_name,
                "item_img": item_img,
                "partner_email": partner, # <--- Used in the link below
                "partner_name": partner_name,
                "last_message": msg["message"],
                "time": msg.get("time_display")
            }

    return render_template("my_chats.html", conversations=conversations.values(), user=session["user"])

# 3. Specific Chat Detail
@app.route("/chat/<item_id>/<partner_email>", methods=["GET", "POST"])
def chat_detail(item_id, partner_email):
    if "user" not in session: return redirect(url_for("auth"))
    
    try:
        item = items.find_one({"_id": ObjectId(item_id)})
        partner_user = users.find_one({"email": partner_email})
    except:
        return redirect(url_for("dashboard_shop"))

    partner_name = partner_user["name"] if partner_user else partner_email.split('@')[0]
    
    if not item:
        item = {"_id": item_id, "name": "Archived Item", "photos": [], "photo": ""}

    if request.method == "POST":
        msg = request.form.get("message")
        if msg:
            chats.insert_one({
                "item_id": item_id,
                "sender_email": session["user"]["email"],
                "sender_name": session["user"]["name"],
                "receiver_email": partner_email,
                "receiver_name": partner_name,
                "message": msg,
                "time_display": datetime.now().strftime("%I:%M %p"),
                "time_iso": datetime.now()
            })
        return redirect(url_for("chat_detail", item_id=item_id, partner_email=partner_email))
    
    my_email = session["user"]["email"]
    chat_history = list(chats.find({
        "item_id": item_id,
        "$or": [
            {"sender_email": my_email, "receiver_email": partner_email},
            {"sender_email": partner_email, "receiver_email": my_email}
        ]
    }).sort("time_iso", 1))

    return render_template("chat_detail.html", item=item, chats=chat_history, partner_name=partner_name, partner_email=partner_email, user=session["user"])

# ==========================================
# COMMUNITY
# ==========================================

# --- API: SEND MESSAGE (No Page Reload) ---
@app.route("/api/send_message", methods=["POST"])
def api_send_message():
    if "user" not in session: return jsonify({"error": "Unauthorized"}), 401
    
    data = request.json
    chats.insert_one({
        "item_id": data["item_id"],
        "sender_email": session["user"]["email"],
        "sender_name": session["user"]["name"],
        "receiver_email": data["receiver_email"],
        "receiver_name": data["receiver_name"],
        "message": data["message"],
        "time_display": datetime.now().strftime("%I:%M %p"),
        "time_iso": datetime.now()
    })
    return jsonify({"status": "success", "time": datetime.now().strftime("%I:%M %p")})

# --- API: GET MESSAGES (Live Updates) ---
@app.route("/api/get_messages/<item_id>/<partner_email>")
def api_get_messages(item_id, partner_email):
    if "user" not in session: return jsonify({"error": "Unauthorized"}), 401
    
    my_email = session["user"]["email"]
    
    # Fetch conversation history
    messages = list(chats.find({
        "item_id": item_id,
        "$or": [
            {"sender_email": my_email, "receiver_email": partner_email},
            {"sender_email": partner_email, "receiver_email": my_email}
        ]
    }).sort("time_iso", 1))
    
    # Convert ObjectId to string for JSON compatibility
    for m in messages:
        m["_id"] = str(m["_id"])
        # Add a flag to tell JS if this is 'me' or 'them'
        m["is_me"] = (m["sender_email"] == my_email)
    
    return jsonify(messages)

# ==========================================
@app.route("/community", methods=["GET", "POST"])
def community():
    if "user" not in session: return redirect(url_for("auth"))

    if request.method == "POST":
        content = request.form.get("content")
        file = request.files.get("media") # Changed name to 'media' to support video
        filename = None
        media_type = None

        if file and allowed_file(file.filename):
            filename = secure_filename(file.filename)
            file.save(os.path.join(app.config["UPLOAD_FOLDER"], filename))
            
            # Determine if it is video or image
            ext = filename.rsplit(".", 1)[1].lower()
            if ext in {'mp4', 'mov', 'avi'}:
                media_type = 'video'
            else:
                media_type = 'image'
            
        if content or filename:
            posts.insert_one({
                "author": session["user"]["name"],
                "email": session["user"]["email"],
                "avatar": session["user"].get("avatar", ""),
                "content": content,
                "media": filename,
                "media_type": media_type, # 'image' or 'video'
                "likes": [],
                "comments": [],
                "created_at": datetime.now()
            })
            return redirect(url_for("community"))

    all_posts = list(posts.find().sort("created_at", -1))
    return render_template("community.html", posts=all_posts, user=session["user"])

@app.route("/like_post/<post_id>")
def like_post(post_id):
    if "user" not in session: return jsonify({"error": "Login required"})
    email = session["user"]["email"]
    post = posts.find_one({"_id": ObjectId(post_id)})
    if email in post.get("likes", []):
        posts.update_one({"_id": ObjectId(post_id)}, {"$pull": {"likes": email}})
    else:
        posts.update_one({"_id": ObjectId(post_id)}, {"$addToSet": {"likes": email}})
    return redirect(request.referrer + f"#post-{post_id}") # Scroll back to post

@app.route("/add_comment/<post_id>", methods=["POST"])
def add_comment(post_id):
    if "user" not in session: return redirect(url_for("auth"))
    text = request.form.get("comment_text")
    
    if text:
        comment_data = {
            "user": session["user"]["name"],
            "avatar": session["user"].get("avatar", ""),
            "text": text,
            "time": datetime.now()
        }
        posts.update_one({"_id": ObjectId(post_id)}, {"$push": {"comments": comment_data}})
        
    return redirect(request.referrer + f"#post-{post_id}")
@app.route("/checkout/<item_id>")
def checkout(item_id):
    if "user" not in session: return redirect(url_for("auth"))
    
    item = items.find_one({"_id": ObjectId(item_id)})
    
    # Security: Ensure only the winner can pay
    if item["winner"] != session["user"]["email"]:
        flash("You are not the winner of this item.", "danger")
        return redirect(url_for("dashboard_shop"))

    return render_template("checkout.html", item=item, key=STRIPE_PUBLISHABLE_KEY)

# 2. CREATE SESSION & REDIRECT TO STRIPE
@app.route("/create-checkout-session/<item_id>", methods=["POST"])
def create_checkout_session(item_id):
    item = items.find_one({"_id": ObjectId(item_id)})
    
    # DEBUG: Print keys to terminal (Don't share this screenshot publicly)
    print(f"DEBUG: Secret Key Loaded? {stripe.api_key is not None}")
    if stripe.api_key:
        print(f"DEBUG: Secret Key starts with: {stripe.api_key[:8]}...") 

    try:
        checkout_session = stripe.checkout.Session.create(
            payment_method_types=['card'],
            line_items=[{
                'price_data': {
                    'currency': 'inr', 
                    'product_data': {
                        'name': item['name'],
                    },
                    'unit_amount': int(item.get('final_price', item['price']) * 100), 
                },
                'quantity': 1,
            }],
            mode='payment',
            success_url=url_for('payment_success', item_id=item_id, _external=True) + '?session_id={CHECKOUT_SESSION_ID}',
            cancel_url=url_for('checkout', item_id=item_id, _external=True),
            customer_email=session["user"]["email"],
        )
        return redirect(checkout_session.url, code=303)
    
    except Exception as e:
        # --- THIS PRINTS THE ERROR TO YOUR TERMINAL ---
        print("\n\n################ STRIPE ERROR ################")
        print(e)
        print("##############################################\n\n")
        
        flash(f"Stripe Error: {str(e)}", "danger")
        return redirect(url_for('checkout', item_id=item_id)) 

# 3. PAYMENT SUCCESS (Generate Receipt & Order)
@app.route("/payment_success/<item_id>")
def payment_success(item_id):
    if "user" not in session: return redirect(url_for("auth"))
    
    # Verify the session ID exists (Basic security)
    session_id = request.args.get('session_id')
    if not session_id:
        return redirect(url_for('dashboard_shop'))

    item = items.find_one({"_id": ObjectId(item_id)})
    
    # Only create order if not already paid
    if item['status'] != 'completed':
        
        # 1. Create Order Record (The Receipt Data)
        order_data = {
            "order_id": f"ORD-{int(datetime.now().timestamp())}", # Generate readable Order ID
            "stripe_session_id": session_id,
            "item_id": item_id,
            "item_name": item["name"],
            "price": item.get("final_price", item["price"]),
            "buyer_email": session["user"]["email"],
            "buyer_name": session["user"]["name"],
            "seller_email": item["user_email"],
            "seller_name": item["user"],
            "date": datetime.now(),
            "status": "Paid Online",
            "photo": item.get("photos", [""])[0] if item.get("photos") else item.get("photo", "")
        }
        new_order = orders.insert_one(order_data)

        # 2. Mark Item as Completed (Removes from Shop)
        items.update_one({"_id": ObjectId(item_id)}, {
            "$set": {
                "payment_status": "paid",
                "status": "completed",
                "sold_at": datetime.now()
            }
        })
        
        # Fetch the newly created order to show in receipt
        receipt_order = orders.find_one({"_id": new_order.inserted_id})
    else:
        # If already paid, find the existing order to show receipt
        receipt_order = orders.find_one({"item_id": item_id})

    return render_template("receipt.html", order=receipt_order)

# ==========================================
# RECEIPT ROUTE (This was missing)
# ==========================================
@app.route("/receipt/<order_id>")
def view_receipt(order_id):
    if "user" not in session: return redirect(url_for("auth"))
    
    try:
        oid = ObjectId(order_id)
    except:
        return redirect(url_for("my_orders"))

    # Find order in DB
    order = orders.find_one({"_id": oid})
    
    if not order:
        flash("Receipt not found.", "danger")
        return redirect(url_for("my_orders"))

    return render_template("receipt.html", order=order)
# --- ROUTE: CONNECT PAYMENT (Upload QR) ---
@app.route("/connect_payment", methods=["POST"])
def connect_payment():
    if "user" not in session: return redirect(url_for("auth"))
    
    user_id = session["user"]["id"]
    file = request.files.get("qr_image")
    upi_id = request.form.get("upi_id")
    
    update_data = {}
    
    if file and allowed_file(file.filename):
        filename = "QR_" + secure_filename(file.filename)
        file.save(os.path.join(app.config["UPLOAD_FOLDER"], filename))
        update_data["qr_code"] = filename
        
    if upi_id:
        update_data["upi_id"] = upi_id
        
    if update_data:
        # Save to User Profile
        users.update_one({"_id": ObjectId(user_id)}, {"$set": update_data})
        # Update Session so we see changes immediately
        session["user"].update(update_data)
        flash("Payment details updated successfully!", "success")
    
    return redirect(url_for("dashboard_profile"))
@app.route("/admin")
def admin_dashboard():
    # Security: Lock this page
    if "user" not in session or session["user"]["email"] != ADMIN_EMAIL:
        flash("Unauthorized Access.", "danger")
        return redirect(url_for("dashboard"))

    # Fetch all orders
    all_orders = list(orders.find().sort("date", -1))
    
    payout_list = []
    
    for order in all_orders:
        # Safe Get: If seller_email is missing, skip this order or handle gracefully
        seller_email = order.get("seller_email")
        
        if seller_email:
            seller = users.find_one({"email": seller_email})
            seller_upi = seller.get("upi_id", "Not Linked") if seller else "Unknown User"
            seller_qr = seller.get("qr_code", None) if seller else None
        else:
            seller_upi = "No Email Data"
            seller_qr = None

        # Build object safely using .get() for everything
        payout_data = {
            "order_id": order.get("order_id", str(order["_id"])),
            "amount": order.get("price", 0),
            "date": order.get("date"),
            "status": order.get("status", "Unknown"),
            "item_name": order.get("item_name", "Unknown Item"),
            
            # --- FIX HERE: Use .get() ---
            "seller_name": order.get("seller_name", "Unknown Seller"),
            "seller_email": order.get("seller_email", "No Email"),
            
            # Critical Payout Info
            "seller_upi": seller_upi,
            "seller_qr": seller_qr,
            "payout_status": order.get("payout_status", "Pending")
        }
        payout_list.append(payout_data)

    return render_template("admin_dashboard.html", orders=payout_list)
# 2. Action: Mark that you have paid the seller
@app.route("/admin/mark_paid/<order_id>")
def mark_payout_complete(order_id):
    if "user" not in session or session["user"]["email"] != ADMIN_EMAIL:
        return redirect(url_for("dashboard"))
    
    # Find order by Custom ID or ObjectId
    orders.update_one({"order_id": order_id}, {
        "$set": {"payout_status": "Paid"}
    })
    
    flash(f"Order {order_id} marked as Paid to Seller.", "success")
    return redirect(url_for("admin_dashboard"))


# ==========================================
# FARM-BOT AI CHAT ROUTE
# ==========================================
genai.configure(api_key=os.getenv("GEMINI_API_KEY"))
# CHANGE THIS LINE inside ai_chat():
model = genai.GenerativeModel('gemini-2.5-flash')

@app.route("/api/chat", methods=["POST"])
def ai_chat():
    data = request.json
    user_msg = data.get("message", "")
    
    # 1. Check if Key Exists
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        return jsonify({"reply": "System Error: API Key missing on server."})

    try:
        # 2. Configure with your key
        genai.configure(api_key=api_key)
        
        # 3. USE THE CORRECT MODEL NAME YOU FOUND
        model = genai.GenerativeModel('gemini-2.5-flash') 
        
        context = (
            "You are FarmBot, a helpful AI assistant for 'FarmConnect'. "
            "Answer strictly about farming, crops, prices, and agriculture in India. "
            "Keep answers short (under 50 words) and friendly. "
            f"User asks: {user_msg}"
        )

        # 4. Generate Response
        response = model.generate_content(context)
        
        if response.text:
            return jsonify({"reply": response.text})
        else:
            return jsonify({"reply": "I couldn't generate a text response."})
        
    except Exception as e:
        print(f"\n###### GEMINI ERROR: {e} ######\n")
        return jsonify({"reply": "Sorry, I'm having trouble connecting. Please try again."})

if __name__ == "__main__":
    app.run(debug=True)