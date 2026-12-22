"""Built-in, original, royalty-free layout template gallery for OnDeck."""

from typing import Any, Dict, List, Optional

from . import sanitize


def _rect(
    left: int,
    top: int,
    width: int,
    height: int,
    zindex: int,
    bg: str,
    *,
    border: str = "0px solid #ffffff",
    radius: int = 0,
    opacity: float = 1.0,
    shape: str = "rect",
) -> Dict[str, Any]:
    css_parts = [
        f"background-color: {bg}",
        f"border-radius: {radius}px" if radius else "border-radius: 0px",
        f"border: {border}",
    ]
    return {
        "kind": "html",
        "shape": shape,
        "left": int(left),
        "top": int(top),
        "width": int(width),
        "height": int(height),
        "zindex": int(zindex),
        "transparent": str(bg).strip().lower() == "transparent",
        "opacity": opacity,
        "css": "; ".join(css_parts) + ";",
        "html": "",
    }


def _rounded(
    left: int,
    top: int,
    width: int,
    height: int,
    zindex: int,
    bg: str,
    *,
    radius: int = 24,
    border: str = "0px solid #ffffff",
    opacity: float = 1.0,
) -> Dict[str, Any]:
    return _rect(left, top, width, height, zindex, bg, border=border, radius=radius, opacity=opacity, shape="rounded")


def _circle(
    left: int,
    top: int,
    size: int,
    zindex: int,
    bg: str,
    *,
    border: str = "0px solid #ffffff",
    opacity: float = 1.0,
) -> Dict[str, Any]:
    return _rect(left, top, size, size, zindex, bg, border=border, radius=9999, opacity=opacity, shape="circle")


def _line(
    left: int,
    top: int,
    width: int,
    thickness: int,
    zindex: int,
    color: str,
    opacity: float = 1.0,
) -> Dict[str, Any]:
    return _rect(left, top, width, thickness, zindex, color, border="0px solid #ffffff", radius=0, opacity=opacity, shape="line")


def _text(
    left: int,
    top: int,
    width: int,
    height: int,
    zindex: int,
    html: str,
    *,
    font: str = "Montserrat",
    size: int = 44,
    weight: int = 400,
    color: str = "#ffffff",
    align: str = "left",
    line_height: str = "120%",
    letter_spacing: str = "0px",
    bg: str = "transparent",
    shadow: Optional[str] = None,
    style: str = "normal",
    padding: str = "0px",
    radius: int = 0,
    border: Optional[str] = None,
    opacity: float = 1.0,
) -> Dict[str, Any]:
    css_parts = [
        f"font-family: {font}",
        f"font-size: {int(size)}px",
        f"font-weight: {int(weight)}",
        f"font-style: {style}",
        f"color: {color}",
        f"background-color: {bg}",
        f"text-align: {align}",
        f"line-height: {line_height}",
        f"letter-spacing: {letter_spacing}",
    ]
    if shadow:
        css_parts.append(f"text-shadow: {shadow}")
    if padding and padding != "0px":
        css_parts.append(f"padding: {padding}")
    if radius:
        css_parts.append(f"border-radius: {int(radius)}px")
    if border:
        css_parts.append(f"border: {border}")
    return {
        "kind": "html",
        "left": int(left),
        "top": int(top),
        "width": int(width),
        "height": int(height),
        "zindex": int(zindex),
        "transparent": str(bg).strip().lower() == "transparent",
        "opacity": opacity,
        "fonts": [font],
        "css": "; ".join(css_parts) + ";",
        "html": html,
    }


CATEGORIES: List[str] = [
    "Promotions",
    "Dining & Menus",
    "Events & Entertainment",
    "Holidays",
    "Wayfinding & Info",
    "Welcome & Announcements",
]


_RAW_TEMPLATES: List[Dict[str, Any]] = [
    # ------------------------------------------------------------------
    # PROMOTIONS (3)
    # ------------------------------------------------------------------
    {
        "id": "tpl_hot_seat_giveaway",
        "name": "Hot Seat Cash Giveaway",
        "category": "Promotions",
        "orientation": "landscape",
        "canvas_width": 1920,
        "canvas_height": 1080,
        "background_color": "#0b1020",
        "description": "High-contrast obsidian and gold giveaway announcement with big prize callout.",
        "tags": ["giveaway", "cash", "drawing", "casino", "gold"],
        "regions": [
            _circle(1380, -240, 760, 1, "#1e293b", opacity=0.45),
            _circle(-220, 620, 620, 1, "#92400e", opacity=0.22),
            _rect(64, 56, 1792, 968, 2, "transparent", border="4px solid #d4af37", radius=24),
            _rounded(710, 128, 500, 64, 3, "#d4af37", radius=32),
            _text(710, 138, 500, 48, 4, "PLAYERS CLUB EXCLUSIVE", font="Montserrat", size=24, weight=700, color="#0b1020", align="center", letter_spacing="3px"),
            _text(140, 230, 1640, 130, 5, "HOT SEAT GIVEAWAY", font="Oswald", size=112, weight=700, color="#ffffff", align="center", letter_spacing="4px"),
            _line(560, 386, 800, 5, 6, "#d4af37"),
            _text(140, 420, 1640, 220, 7, "$10,000", font="Georgia", size=190, weight=700, color="#facc15", align="center", shadow="0 6px 24px rgba(0,0,0,0.65)"),
            _text(220, 648, 1480, 76, 8, "IN CASH &amp; FREE PLAY PRIZES EVERY FRIDAY NIGHT", font="Montserrat", size=38, weight=600, color="#e2e8f0", align="center", letter_spacing="2px"),
            _rounded(480, 770, 960, 120, 9, "#172038", radius=20, border="2px solid #d4af37"),
            _text(500, 800, 920, 64, 10, "DRAWINGS EVERY 30 MINUTES &nbsp;•&nbsp; 6 PM – 10 PM", font="Montserrat", size=34, weight=700, color="#ffffff", align="center"),
            _text(140, 938, 1640, 44, 11, "Must be actively playing with your Players Club card to qualify. See Promotions Desk for rules.", font="Arial", size=22, weight=400, color="#94a3b8", align="center"),
        ],
    },
    {
        "id": "tpl_weekly_promo_split",
        "name": "Weekly Promotion Split",
        "category": "Promotions",
        "orientation": "landscape",
        "canvas_width": 1920,
        "canvas_height": 1080,
        "background_color": "#0f172a",
        "description": "Bold orange and slate split layout with promo details and a featured offer card.",
        "tags": ["promo", "split", "weekly", "offer", "orange"],
        "regions": [
            _rect(0, 0, 1040, 1080, 1, "#111827"),
            _rect(1040, 0, 880, 1080, 1, "#ea580c"),
            _circle(1220, 180, 520, 2, "#f97316", opacity=0.5),
            _rounded(96, 112, 320, 56, 3, "#ea580c", radius=28),
            _text(96, 122, 320, 38, 4, "WEEKLY SPECIAL", font="Montserrat", size=22, weight=700, color="#ffffff", align="center", letter_spacing="2px"),
            _text(96, 210, 860, 240, 5, "DOUBLE<br>POINTS<br>TUESDAYS", font="Oswald", size=96, weight=700, color="#ffffff", align="left", line_height="102%"),
            _line(96, 540, 180, 8, 6, "#f97316"),
            _text(96, 590, 840, 170, 7, "Swipe at any promotional kiosk between 8 AM and Midnight to activate your 2X multiplier on slots and table games.", font="Arial", size=34, weight=400, color="#cbd5e1", align="left", line_height="140%"),
            _text(96, 860, 840, 70, 8, "EVERY TUESDAY &nbsp;|&nbsp; ALL DAY", font="Montserrat", size=32, weight=700, color="#fdba74", align="left", letter_spacing="2px"),
            _rounded(1140, 200, 680, 680, 3, "#0f172a", radius=36, border="6px solid #fed7aa"),
            _text(1180, 320, 600, 190, 4, "2X", font="Oswald", size=190, weight=700, color="#fdba74", align="center", line_height="100%"),
            _text(1180, 540, 600, 110, 5, "REWARD<br>POINTS", font="Montserrat", size=54, weight=700, color="#ffffff", align="center", line_height="110%", letter_spacing="4px"),
            _line(1320, 710, 320, 4, 6, "#ea580c"),
            _text(1180, 745, 600, 60, 7, "PLUS $5 FREE PLAY", font="Montserrat", size=28, weight=600, color="#cbd5e1", align="center", letter_spacing="2px"),
        ],
    },
    {
        "id": "tpl_vip_rewards_tiers",
        "name": "Players Club Rewards Tiers",
        "category": "Promotions",
        "orientation": "landscape",
        "canvas_width": 1920,
        "canvas_height": 1080,
        "background_color": "#091529",
        "description": "Three-column loyalty tier showcase with clean perk lists and header.",
        "tags": ["players club", "tiers", "vip", "loyalty", "rewards"],
        "regions": [
            _rect(0, 0, 1920, 18, 2, "#d4af37"),
            _text(100, 74, 1720, 96, 3, "PLAYERS CLUB REWARDS", font="Cinzel", size=72, weight=700, color="#f8fafc", align="center", letter_spacing="4px"),
            _text(100, 178, 1720, 50, 4, "PLAY MORE. EARN FASTER. UNLOCK EXCLUSIVE PERKS.", font="Montserrat", size=26, weight=500, color="#fbbf24", align="center", letter_spacing="3px"),
            _rounded(96, 290, 540, 640, 2, "#13233f", radius=24, border="3px solid #94a3b8"),
            _rounded(126, 320, 480, 76, 3, "#64748b", radius=14),
            _text(126, 336, 480, 48, 4, "SILVER TIER", font="Montserrat", size=34, weight=700, color="#ffffff", align="center", letter_spacing="2px"),
            _text(146, 440, 440, 420, 5, "• Birthday Free Play<br><br>• 10% Dining Discount<br><br>• Weekly Bonus Offers<br><br>• Priority Kiosk Access", font="Arial", size=32, weight=400, color="#e2e8f0", align="left", line_height="130%"),
            _rounded(690, 266, 540, 688, 2, "#172b4d", radius=24, border="4px solid #d4af37"),
            _rounded(720, 298, 480, 78, 3, "#d4af37", radius=14),
            _text(720, 314, 480, 48, 4, "GOLD TIER", font="Montserrat", size=34, weight=700, color="#091529", align="center", letter_spacing="2px"),
            _text(740, 425, 440, 440, 5, "• 2X Point Multipliers<br><br>• 20% Dining Discount<br><br>• Free Event Tickets<br><br>• Complimentary Valet<br><br>• Dedicated Host", font="Arial", size=32, weight=400, color="#f8fafc", align="left", line_height="128%"),
            _rounded(1284, 290, 540, 640, 2, "#13233f", radius=24, border="3px solid #e2e8f0"),
            _rounded(1314, 320, 480, 76, 3, "#e2e8f0", radius=14),
            _text(1314, 336, 480, 48, 4, "PLATINUM TIER", font="Montserrat", size=34, weight=700, color="#091529", align="center", letter_spacing="2px"),
            _text(1334, 440, 440, 420, 5, "• 3X Point Multipliers<br><br>• Comp Hotel Nights<br><br>• VIP Lounge Entry<br><br>• Monthly Cash Back", font="Arial", size=32, weight=400, color="#e2e8f0", align="left", line_height="130%"),
            _text(100, 990, 1720, 44, 6, "Enroll free at the Players Club Desk with a valid photo ID.", font="Montserrat", size=24, weight=500, color="#94a3b8", align="center"),
        ],
    },

    # ------------------------------------------------------------------
    # DINING & MENUS (4)
    # ------------------------------------------------------------------
    {
        "id": "tpl_classic_menu_landscape",
        "name": "Restaurant Menu Board",
        "category": "Dining & Menus",
        "orientation": "landscape",
        "canvas_width": 1920,
        "canvas_height": 1080,
        "background_color": "#1c1917",
        "description": "Warm charcoal and amber two-column restaurant menu board with clear prices.",
        "tags": ["menu", "dining", "restaurant", "food", "prices"],
        "regions": [
            _rect(0, 0, 1920, 168, 2, "#292524"),
            _line(0, 168, 1920, 6, 3, "#f59e0b"),
            _text(96, 42, 1180, 92, 4, "SIGNATURE GRILL MENU", font="Oswald", size=76, weight=700, color="#fef3c7", align="left", letter_spacing="3px"),
            _text(1340, 62, 484, 58, 4, "SERVED DAILY 11 AM – 10 PM", font="Montserrat", size=26, weight=600, color="#f59e0b", align="right", letter_spacing="1px"),
            _text(96, 226, 820, 64, 5, "STARTERS &amp; SHARES", font="Oswald", size=46, weight=700, color="#f59e0b", align="left", letter_spacing="2px"),
            _line(96, 294, 800, 3, 6, "#44403c"),
            _text(96, 326, 630, 560, 7, "<b>Crispy Garlic Fries</b><br><span style='color:#a8a29e'>Sea salt, roasted garlic, house aioli</span><br><br><b>Loaded Nacho Platter</b><br><span style='color:#a8a29e'>Cheddar, jalapeños, pico, sour cream</span><br><br><b>Smoked Buffalo Wings</b><br><span style='color:#a8a29e'>8 pc, choice of buffalo or BBQ</span><br><br><b>Artisan Pretzel Bites</b><br><span style='color:#a8a29e'>Warm beer cheese &amp; honey mustard</span>", font="Arial", size=28, weight=400, color="#f5f5f4", align="left", line_height="128%"),
            _text(740, 326, 160, 560, 8, "$9.95<br>&nbsp;<br><br>$14.95<br>&nbsp;<br><br>$15.50<br>&nbsp;<br><br>$11.95", font="Oswald", size=32, weight=700, color="#fbbf24", align="right", line_height="128%"),
            _rect(960, 226, 2, 740, 6, "#44403c"),
            _text(1024, 226, 820, 64, 5, "ENTRÉES &amp; CLASSICS", font="Oswald", size=46, weight=700, color="#f59e0b", align="left", letter_spacing="2px"),
            _line(1024, 294, 800, 3, 6, "#44403c"),
            _text(1024, 326, 630, 560, 7, "<b>Prime Rib Dinner</b><br><span style='color:#a8a29e'>12 oz slow-roasted cut, baked potato</span><br><br><b>Signature Smash Burger</b><br><span style='color:#a8a29e'>Double patty, aged cheddar, brioche</span><br><br><b>Cedar-Plank Salmon</b><br><span style='color:#a8a29e'>Lemon herb butter, seasonal veggies</span><br><br><b>Mushroom Alfredo Pasta</b><br><span style='color:#a8a29e'>Garlic cream, parmesan, grilled bread</span>", font="Arial", size=28, weight=400, color="#f5f5f4", align="left", line_height="128%"),
            _text(1664, 326, 160, 560, 8, "$29.95<br>&nbsp;<br><br>$17.50<br>&nbsp;<br><br>$24.95<br>&nbsp;<br><br>$19.95", font="Oswald", size=32, weight=700, color="#fbbf24", align="right", line_height="128%"),
            _text(96, 1004, 1728, 42, 9, "Ask your server about Players Club dining discounts. Consuming raw or undercooked meats may increase risk of foodborne illness.", font="Arial", size=20, weight=400, color="#78716c", align="center"),
        ],
    },
    {
        "id": "tpl_buffet_hours_portrait",
        "name": "Buffet Hours & Pricing",
        "category": "Dining & Menus",
        "orientation": "portrait",
        "canvas_width": 1080,
        "canvas_height": 1920,
        "background_color": "#231710",
        "description": "Portrait buffet board featuring lunch, dinner, and weekend brunch pricing cards.",
        "tags": ["buffet", "menu", "hours", "pricing", "portrait", "vertical"],
        "regions": [
            _rect(48, 48, 984, 1824, 1, "transparent", border="4px solid #d4a359", radius=28),
            _text(90, 128, 900, 56, 2, "ALL-YOU-CAN-EAT", font="Montserrat", size=30, weight=700, color="#d4a359", align="center", letter_spacing="6px"),
            _text(90, 192, 900, 150, 3, "GRAND BUFFET", font="Cinzel", size=88, weight=700, color="#fff8ed", align="center", line_height="105%"),
            _line(290, 344, 500, 4, 4, "#d4a359"),
            _rounded(104, 420, 872, 340, 2, "#322218", radius=24, border="2px solid #78532a"),
            _text(148, 460, 784, 62, 3, "LUNCH &nbsp;•&nbsp; THU – FRI", font="Oswald", size=46, weight=700, color="#fbbf24", align="left", letter_spacing="2px"),
            _text(148, 534, 784, 50, 4, "11:00 AM – 3:00 PM", font="Montserrat", size=34, weight=600, color="#fde68a", align="left"),
            _text(148, 608, 784, 110, 5, "Carving station, crisp salad bar, warm entrées, soup bar &amp; house-made desserts.", font="Arial", size=28, weight=400, color="#e7e5e4", align="left", line_height="135%"),
            _text(740, 460, 190, 80, 6, "$21.95", font="Oswald", size=58, weight=700, color="#ffffff", align="right"),
            _rounded(104, 816, 872, 340, 2, "#322218", radius=24, border="2px solid #78532a"),
            _text(148, 856, 784, 62, 3, "DINNER &nbsp;•&nbsp; THU – SUN", font="Oswald", size=46, weight=700, color="#fbbf24", align="left", letter_spacing="2px"),
            _text(148, 930, 784, 50, 4, "4:00 PM – 9:00 PM", font="Montserrat", size=34, weight=600, color="#fde68a", align="left"),
            _text(148, 1004, 784, 110, 5, "Prime rib, seafood selections, pasta bar, Asian wok favorites &amp; sweet table.", font="Arial", size=28, weight=400, color="#e7e5e4", align="left", line_height="135%"),
            _text(740, 856, 190, 80, 6, "$34.95", font="Oswald", size=58, weight=700, color="#ffffff", align="right"),
            _rounded(104, 1212, 872, 340, 2, "#322218", radius=24, border="2px solid #78532a"),
            _text(148, 1252, 784, 62, 3, "WEEKEND BRUNCH", font="Oswald", size=46, weight=700, color="#fbbf24", align="left", letter_spacing="2px"),
            _text(148, 1326, 784, 50, 4, "SAT – SUN &nbsp;•&nbsp; 10:00 AM – 3:00 PM", font="Montserrat", size=32, weight=600, color="#fde68a", align="left"),
            _text(148, 1400, 784, 110, 5, "Made-to-order omelets, Belgian waffles, carved ham, fresh fruit &amp; pastries.", font="Arial", size=28, weight=400, color="#e7e5e4", align="left", line_height="135%"),
            _text(740, 1252, 190, 80, 6, "$27.95", font="Oswald", size=58, weight=700, color="#ffffff", align="right"),
            _rounded(160, 1624, 760, 96, 3, "#d4a359", radius=48),
            _text(160, 1648, 760, 52, 4, "PLAYERS CLUB MEMBERS SAVE $3", font="Montserrat", size=30, weight=700, color="#231710", align="center", letter_spacing="1px"),
            _text(90, 1766, 900, 56, 5, "Menu items and pricing subject to change on holidays.", font="Arial", size=24, weight=400, color="#a8a29e", align="center"),
        ],
    },
    {
        "id": "tpl_cocktail_bar_portrait",
        "name": "Cocktail & Lounge Specials",
        "category": "Dining & Menus",
        "orientation": "portrait",
        "canvas_width": 1080,
        "canvas_height": 1920,
        "background_color": "#2b0d18",
        "description": "Deep burgundy and gold lounge menu ideal for bars and vertical cocktail boards.",
        "tags": ["bar", "cocktail", "drinks", "lounge", "portrait", "vertical"],
        "regions": [
            _circle(540, -180, 760, 1, "#4c1428", opacity=0.65),
            _rect(54, 54, 972, 1812, 2, "transparent", border="3px solid #eab308"),
            _text(100, 130, 880, 48, 3, "CRAFTED NIGHTLY", font="Montserrat", size=26, weight=600, color="#eab308", align="center", letter_spacing="6px"),
            _text(100, 190, 880, 180, 4, "SIGNATURE<br>COCKTAILS", font="Cinzel", size=88, weight=700, color="#fff7ed", align="center", line_height="108%"),
            _line(310, 410, 460, 3, 5, "#eab308"),
            _text(120, 480, 680, 1080, 6, "<b>Golden Old Fashioned</b><br><span style='color:#fbcfe8'>Small-batch bourbon, demerara, orange peel</span><br><br><b>Spiced Paloma</b><br><span style='color:#fbcfe8'>Reposado tequila, grapefruit, jalapeño lime</span><br><br><b>Velvet Espresso Martini</b><br><span style='color:#fbcfe8'>Vodka, cold brew, coffee liqueur, vanilla</span><br><br><b>Berry Mule</b><br><span style='color:#fbcfe8'>Blackberry purée, ginger beer, fresh mint</span><br><br><b>House Cabernet / Chardonnay</b><br><span style='color:#fbcfe8'>Ask bartender for featured vintage</span><br><br><b>Local Craft Drafts</b><br><span style='color:#fbcfe8'>Rotating seasonal taps — 16 oz pour</span>", font="Georgia", size=34, weight=400, color="#ffffff", align="left", line_height="130%"),
            _text(790, 480, 170, 1080, 7, "$14<br>&nbsp;<br><br>$13<br>&nbsp;<br><br>$15<br>&nbsp;<br><br>$12<br>&nbsp;<br><br>$11<br>&nbsp;<br><br>$8", font="Oswald", size=44, weight=700, color="#facc15", align="right", line_height="130%"),
            _rounded(140, 1610, 800, 120, 4, "#4c1428", radius=20, border="2px solid #eab308"),
            _text(160, 1632, 760, 78, 5, "HAPPY HOUR &nbsp;•&nbsp; DAILY 4 PM – 6 PM<br><span style='font-size:24px;color:#fde68a'>$2 OFF ALL DRAFTS &amp; HOUSE WELLS</span>", font="Montserrat", size=30, weight=700, color="#ffffff", align="center", line_height="130%"),
            _text(100, 1782, 880, 44, 6, "Please enjoy responsibly. Must be 21+ to purchase alcohol.", font="Arial", size=22, weight=400, color="#d6b4c2", align="center"),
        ],
    },
    {
        "id": "tpl_cafe_deli_specials",
        "name": "Deli & Café Daily Specials",
        "category": "Dining & Menus",
        "orientation": "landscape",
        "canvas_width": 1920,
        "canvas_height": 1080,
        "background_color": "#f8f4ec",
        "description": "Bright editorial deli board with forest green header and featured Chef's Pick card.",
        "tags": ["deli", "cafe", "lunch", "specials", "menu"],
        "regions": [
            _rect(0, 0, 1920, 190, 2, "#14532d"),
            _text(96, 46, 1140, 96, 3, "DELI &amp; CAFÉ DAILY SPECIALS", font="Oswald", size=78, weight=700, color="#fef9c3", align="left", letter_spacing="3px"),
            _text(1280, 68, 544, 56, 3, "FRESH MADE TO ORDER", font="Montserrat", size=28, weight=600, color="#bbf7d0", align="right", letter_spacing="2px"),
            _rounded(96, 260, 720, 720, 2, "#14532d", radius=28),
            _rounded(146, 314, 280, 54, 3, "#f59e0b", radius=27),
            _text(146, 324, 280, 36, 4, "CHEF'S PICK", font="Montserrat", size=22, weight=700, color="#1c1917", align="center", letter_spacing="2px"),
            _text(146, 404, 620, 160, 5, "Smoked Turkey<br>Club Sandwich", font="Georgia", size=62, weight=700, color="#ffffff", align="left", line_height="112%"),
            _line(146, 594, 220, 5, 6, "#f59e0b"),
            _text(146, 632, 620, 160, 7, "Oven-roasted turkey, applewood bacon, swiss cheese, avocado &amp; herb mayo on toasted sourdough.", font="Arial", size=30, weight=400, color="#dcfce7", align="left", line_height="138%"),
            _text(146, 826, 620, 96, 8, "$13.95  <span style='font-size:28px;color:#bbf7d0'>w/ chips &amp; pickle</span>", font="Oswald", size=72, weight=700, color="#fde047", align="left"),
            _text(896, 268, 928, 64, 4, "QUICK BITES &amp; COMBOS", font="Oswald", size=50, weight=700, color="#14532d", align="left", letter_spacing="2px"),
            _line(896, 338, 928, 4, 5, "#d6d3d1"),
            _text(896, 378, 700, 560, 6, "<b>Soup &amp; Half Sandwich</b><br><span style='color:#57534e'>Tomato basil or clam chowder bowl</span><br><br><b>Italian Hero Sub</b><br><span style='color:#57534e'>Salami, capicola, provolone, vinaigrette</span><br><br><b>Crispy Chicken Caesar Wrap</b><br><span style='color:#57534e'>Romaine, shaved parmesan, flour tortilla</span><br><br><b>Artisan Espresso &amp; Pastry</b><br><span style='color:#57534e'>Any 16 oz latte plus morning muffin</span>", font="Arial", size=30, weight=400, color="#1c1917", align="left", line_height="128%"),
            _text(1624, 378, 200, 560, 7, "$11.50<br>&nbsp;<br><br>$14.25<br>&nbsp;<br><br>$12.95<br>&nbsp;<br><br>$7.95", font="Oswald", size=36, weight=700, color="#b45309", align="right", line_height="128%"),
        ],
    },

    # ------------------------------------------------------------------
    # EVENTS & ENTERTAINMENT (3)
    # ------------------------------------------------------------------
    {
        "id": "tpl_live_music_tonight",
        "name": "Live Entertainment Tonight",
        "category": "Events & Entertainment",
        "orientation": "landscape",
        "canvas_width": 1920,
        "canvas_height": 1080,
        "background_color": "#130b24",
        "description": "Vibrant midnight-violet and orange spotlight layout for bands, DJs, and comedy.",
        "tags": ["music", "concert", "live", "band", "entertainment", "tonight"],
        "regions": [
            _circle(-140, -140, 760, 1, "#4c1d95", opacity=0.42),
            _circle(1280, 380, 820, 1, "#c2410c", opacity=0.32),
            _rounded(120, 132, 340, 60, 3, "#f97316", radius=30),
            _text(120, 144, 340, 40, 4, "LIVE TONIGHT", font="Montserrat", size=24, weight=700, color="#ffffff", align="center", letter_spacing="4px"),
            _text(120, 240, 1680, 260, 5, "THE MIDNIGHT<br>HORNS BAND", font="Oswald", size=128, weight=700, color="#ffffff", align="left", line_height="100%", letter_spacing="2px"),
            _text(120, 530, 1280, 80, 6, "CLASSIC ROCK &nbsp;•&nbsp; SOUL &nbsp;•&nbsp; HIGH-ENERGY DANCE HITS", font="Montserrat", size=32, weight=600, color="#fdba74", align="left", letter_spacing="3px"),
            _line(120, 646, 1680, 3, 7, "#6d28d9"),
            _text(120, 700, 480, 180, 8, "<span style='font-size:22px;color:#c4b5fd;letter-spacing:3px'>WHEN</span><br>FRIDAY &nbsp;|&nbsp; 8:00 PM", font="Oswald", size=54, weight=700, color="#ffffff", align="left", line_height="135%"),
            _text(680, 700, 560, 180, 8, "<span style='font-size:22px;color:#c4b5fd;letter-spacing:3px'>WHERE</span><br>CENTER BAR STAGE", font="Oswald", size=54, weight=700, color="#ffffff", align="left", line_height="135%"),
            _rounded(1320, 710, 480, 128, 8, "#f97316", radius=64),
            _text(1320, 742, 480, 68, 9, "FREE ADMISSION", font="Montserrat", size=36, weight=700, color="#130b24", align="center", letter_spacing="2px"),
            _text(120, 954, 1680, 48, 10, "Must be 21+ to attend lounge performances. Seating is first come, first served.", font="Arial", size=24, weight=400, color="#a78bfa", align="left"),
        ],
    },
    {
        "id": "tpl_upcoming_events_3col",
        "name": "Upcoming Events Lineup",
        "category": "Events & Entertainment",
        "orientation": "landscape",
        "canvas_width": 1920,
        "canvas_height": 1080,
        "background_color": "#0f172a",
        "description": "Clean three-card upcoming events calendar with dates, venues, and descriptions.",
        "tags": ["events", "calendar", "upcoming", "schedule", "shows"],
        "regions": [
            _text(96, 70, 1200, 92, 2, "UPCOMING EVENTS", font="Oswald", size=78, weight=700, color="#ffffff", align="left", letter_spacing="3px"),
            _text(1320, 94, 504, 54, 2, "THIS MONTH", font="Montserrat", size=28, weight=700, color="#2dd4bf", align="right", letter_spacing="4px"),
            _line(96, 180, 1728, 4, 3, "#14b8a6"),
            # Card 1
            _rounded(96, 236, 544, 680, 2, "#1e293b", radius=24, border="2px solid #334155"),
            _rect(96, 236, 544, 168, 3, "#0d9488", radius=22),
            _text(126, 270, 484, 110, 4, "JAN 10<br><span style='font-size:28px;font-weight:500'>7:00 PM</span>", font="Oswald", size=58, weight=700, color="#ffffff", align="center", line_height="108%"),
            _text(136, 444, 464, 130, 5, "Comedy Night<br>Showcase", font="Montserrat", size=44, weight=700, color="#ffffff", align="left", line_height="118%"),
            _text(136, 600, 464, 190, 6, "Three touring stand-up headliners live in the Ballroom. Full bar service available inside.", font="Arial", size=28, weight=400, color="#cbd5e1", align="left", line_height="138%"),
            _text(136, 822, 464, 48, 7, "GRAND BALLROOM &nbsp;•&nbsp; $25", font="Montserrat", size=24, weight=700, color="#5eead4", align="left"),
            # Card 2
            _rounded(688, 236, 544, 680, 2, "#1e293b", radius=24, border="2px solid #334155"),
            _rect(688, 236, 544, 168, 3, "#ea580c", radius=22),
            _text(718, 270, 484, 110, 4, "JAN 17<br><span style='font-size:28px;font-weight:500'>6:30 PM</span>", font="Oswald", size=58, weight=700, color="#ffffff", align="center", line_height="108%"),
            _text(728, 444, 464, 130, 5, "Slot Tournament<br>Championship", font="Montserrat", size=44, weight=700, color="#ffffff", align="left", line_height="118%"),
            _text(728, 600, 464, 190, 6, "Register at the Players Club desk for your chance at the top cash prize pool.", font="Arial", size=28, weight=400, color="#cbd5e1", align="left", line_height="138%"),
            _text(728, 822, 464, 48, 7, "TOURNEVENT BANK &nbsp;•&nbsp; FREE ENTRY", font="Montserrat", size=23, weight=700, color="#fdba74", align="left"),
            # Card 3
            _rounded(1280, 236, 544, 680, 2, "#1e293b", radius=24, border="2px solid #334155"),
            _rect(1280, 236, 544, 168, 3, "#4f46e5", radius=22),
            _text(1310, 270, 484, 110, 4, "JAN 24<br><span style='font-size:28px;font-weight:500'>8:30 PM</span>", font="Oswald", size=58, weight=700, color="#ffffff", align="center", line_height="108%"),
            _text(1320, 444, 464, 130, 5, "Tribute Band<br>Concert", font="Montserrat", size=44, weight=700, color="#ffffff", align="left", line_height="118%"),
            _text(1320, 600, 464, 190, 6, "An unforgettable night of classic hits performed live on the main stage. Doors open 7:30 PM.", font="Arial", size=28, weight=400, color="#cbd5e1", align="left", line_height="138%"),
            _text(1320, 822, 464, 48, 7, "EVENT CENTER &nbsp;•&nbsp; $30", font="Montserrat", size=24, weight=700, color="#a5b4fc", align="left"),
            _text(96, 976, 1728, 44, 8, "Tickets available at the Box Office and Players Club Desk.", font="Montserrat", size=24, weight=500, color="#94a3b8", align="center"),
        ],
    },
    {
        "id": "tpl_banquet_event_portrait",
        "name": "Banquet & Ballroom Welcome",
        "category": "Events & Entertainment",
        "orientation": "portrait",
        "canvas_width": 1080,
        "canvas_height": 1920,
        "background_color": "#faf7f2",
        "description": "Elegant ivory and gold vertical welcome poster for banquets, galas, and meetings.",
        "tags": ["banquet", "ballroom", "gala", "wedding", "conference", "portrait"],
        "regions": [
            _rect(56, 56, 968, 1808, 1, "transparent", border="5px solid #b48a3e"),
            _rect(76, 76, 928, 1768, 2, "transparent", border="1px solid #b48a3e"),
            _text(120, 260, 840, 56, 3, "WELCOME TO", font="Montserrat", size=28, weight=600, color="#b48a3e", align="center", letter_spacing="8px"),
            _line(340, 342, 400, 3, 4, "#b48a3e"),
            _text(120, 430, 840, 360, 5, "ANNUAL<br>COMMUNITY<br>GALA", font="Cinzel", size=92, weight=700, color="#1f2937", align="center", line_height="115%"),
            _line(340, 840, 400, 3, 6, "#b48a3e"),
            _text(140, 916, 800, 120, 7, "An evening of dining, recognition,<br>and live entertainment.", font="Georgia", size=38, weight=400, color="#4b5563", align="center", style="italic", line_height="135%"),
            _rounded(140, 1130, 800, 410, 3, "#f1ebe0", radius=16, border="2px solid #d6c3a1"),
            _text(180, 1180, 720, 310, 4, "<span style='color:#92400e;font-size:24px;letter-spacing:4px'>LOCATION</span><br><b>Sierra Ballroom</b><br><br><span style='color:#92400e;font-size:24px;letter-spacing:4px'>SCHEDULE</span><br>5:30 PM &nbsp;Cocktail Reception<br>6:30 PM &nbsp;Dinner &amp; Program", font="Montserrat", size=34, weight=500, color="#1f2937", align="center", line_height="135%"),
            _text(140, 1660, 800, 80, 5, "DECEMBER 18, 2026", font="Cinzel", size=40, weight=700, color="#b48a3e", align="center", letter_spacing="4px"),
        ],
    },

    # ------------------------------------------------------------------
    # HOLIDAYS (4)
    # ------------------------------------------------------------------
    {
        "id": "tpl_holiday_celebration",
        "name": "Holiday Celebration & Hours",
        "category": "Holidays",
        "orientation": "landscape",
        "canvas_width": 1920,
        "canvas_height": 1080,
        "background_color": "#7f1d1d",
        "description": "Festive crimson and warm gold holiday greeting with hours schedule panel.",
        "tags": ["holiday", "christmas", "seasonal", "hours", "greeting"],
        "regions": [
            _circle(1440, -180, 620, 1, "#991b1b", opacity=0.75),
            _circle(-140, 620, 580, 1, "#991b1b", opacity=0.65),
            _rect(54, 54, 1812, 972, 2, "transparent", border="4px solid #fbbf24", radius=24),
            _text(120, 168, 960, 64, 3, "SEASON'S GREETINGS", font="Montserrat", size=32, weight=700, color="#fde68a", align="left", letter_spacing="6px"),
            _text(120, 260, 960, 320, 4, "Happy<br>Holidays!", font="Cinzel", size=144, weight=700, color="#ffffff", align="left", line_height="102%", shadow="0 6px 24px rgba(0,0,0,0.45)"),
            _line(120, 626, 260, 5, 5, "#fbbf24"),
            _text(120, 678, 900, 160, 6, "Wishing you and your family warmth, joy, and good fortune throughout the season from our entire team.", font="Georgia", size=36, weight=400, color="#fef3c7", align="left", style="italic", line_height="140%"),
            _rounded(1140, 188, 640, 704, 3, "#450a0a", radius=28, border="3px solid #fbbf24"),
            _text(1190, 248, 540, 64, 4, "HOLIDAY HOURS", font="Oswald", size=50, weight=700, color="#fbbf24", align="center", letter_spacing="3px"),
            _line(1260, 328, 400, 3, 5, "#92400e"),
            _text(1190, 376, 540, 430, 6, "<b>Casino Floor</b><br><span style='color:#fde68a'>Open 24 Hours Daily</span><br><br><b>Grand Buffet</b><br><span style='color:#fde68a'>Dec 25: 9:00 AM – 8:00 PM</span><br><br><b>Deli &amp; Café</b><br><span style='color:#fde68a'>Regular Hours</span><br><br><b>Gift Shop</b><br><span style='color:#fde68a'>9:00 AM – 9:00 PM</span>", font="Montserrat", size=30, weight=400, color="#ffffff", align="center", line_height="128%"),
        ],
    },
    {
        "id": "tpl_nye_countdown",
        "name": "New Year's Eve Party",
        "category": "Holidays",
        "orientation": "landscape",
        "canvas_width": 1920,
        "canvas_height": 1080,
        "background_color": "#070709",
        "description": "Sleek black and metallic gold New Year's Eve celebration and schedule board.",
        "tags": ["new year", "nye", "2027", "party", "holiday", "gold"],
        "regions": [
            _circle(580, 120, 760, 1, "#29200a", opacity=0.55),
            _rect(48, 48, 1824, 984, 2, "transparent", border="3px solid #d4af37"),
            _text(120, 124, 1680, 56, 3, "RING IN THE NEW YEAR WITH US", font="Montserrat", size=28, weight=600, color="#d4af37", align="center", letter_spacing="8px"),
            _text(120, 200, 1680, 310, 4, "2027", font="Cinzel", size=248, weight=700, color="#fde68a", align="center", letter_spacing="18px", shadow="0 8px 30px rgba(212,175,55,0.45)"),
            _text(120, 520, 1680, 86, 5, "NEW YEAR'S EVE CELEBRATION", font="Oswald", size=64, weight=700, color="#ffffff", align="center", letter_spacing="6px"),
            _line(520, 626, 880, 4, 6, "#d4af37"),
            _rounded(180, 686, 480, 210, 3, "#141210", radius=16, border="2px solid #a16207"),
            _text(200, 720, 440, 140, 4, "<b>LIVE DJ &amp; BAND</b><br><span style='color:#fde68a'>8:00 PM – 1:00 AM</span><br>Center Bar Stage", font="Montserrat", size=30, weight=500, color="#ffffff", align="center", line_height="138%"),
            _rounded(720, 686, 480, 210, 3, "#141210", radius=16, border="2px solid #a16207"),
            _text(740, 720, 440, 140, 4, "<b>MIDNIGHT TOAST</b><br><span style='color:#fde68a'>12:00 AM SHARP</span><br>Party Favors Included", font="Montserrat", size=30, weight=500, color="#ffffff", align="center", line_height="138%"),
            _rounded(1260, 686, 480, 210, 3, "#141210", radius=16, border="2px solid #a16207"),
            _text(1280, 720, 440, 140, 4, "<b>CASH DRAWINGS</b><br><span style='color:#fde68a'>9 PM – 1 AM</span><br>$25,000 Total Prizes", font="Montserrat", size=30, weight=500, color="#ffffff", align="center", line_height="138%"),
            _text(120, 944, 1680, 44, 6, "DECEMBER 31 &nbsp;•&nbsp; NO COVER CHARGE &nbsp;•&nbsp; 21+ ONLY", font="Montserrat", size=24, weight=600, color="#cbd5e1", align="center", letter_spacing="4px"),
        ],
    },
    {
        "id": "tpl_summer_promo",
        "name": "Summer Splash Promotion",
        "category": "Holidays",
        "orientation": "landscape",
        "canvas_width": 1920,
        "canvas_height": 1080,
        "background_color": "#0c4a6e",
        "description": "Bright ocean teal and sunset coral promo layout for summer events and giveaways.",
        "tags": ["summer", "july", "outdoor", "promo", "seasonal"],
        "regions": [
            _circle(1340, -200, 760, 1, "#fb923c", opacity=0.45),
            _circle(-180, 600, 640, 1, "#0ea5e9", opacity=0.35),
            _rect(0, 880, 1920, 200, 2, "#075985"),
            _rounded(110, 118, 360, 56, 3, "#f97316", radius=28),
            _text(110, 128, 360, 38, 4, "SEASONAL EVENT", font="Montserrat", size=22, weight=700, color="#ffffff", align="center", letter_spacing="3px"),
            _text(110, 210, 1220, 280, 5, "SUMMER<br>SPLASH!", font="Oswald", size=144, weight=700, color="#ffffff", align="left", line_height="96%", letter_spacing="4px", shadow="0 6px 18px rgba(0,0,0,0.3)"),
            _text(110, 540, 1120, 160, 6, "Hot days, cool prizes! Win outdoor gear, resort stays, and Bonus Free Play every weekend all summer long.", font="Arial", size=38, weight=400, color="#e0f2fe", align="left", line_height="136%"),
            _rounded(1220, 290, 560, 440, 3, "#ffffff", radius=32),
            _text(1260, 354, 480, 80, 4, "SATURDAYS", font="Montserrat", size=34, weight=700, color="#0284c7", align="center", letter_spacing="4px"),
            _text(1260, 440, 480, 150, 5, "$5,000", font="Oswald", size=128, weight=700, color="#ea580c", align="center", line_height="100%"),
            _text(1260, 608, 480, 70, 6, "GRAND PRIZE DRAWING", font="Montserrat", size=24, weight=700, color="#0f172a", align="center", letter_spacing="2px"),
            _text(110, 944, 1700, 62, 7, "MEMORIAL DAY THROUGH LABOR DAY &nbsp;•&nbsp; SEE PLAYERS CLUB FOR DETAILS", font="Montserrat", size=30, weight=700, color="#fef08a", align="center", letter_spacing="2px"),
        ],
    },
    {
        "id": "tpl_autumn_harvest_portrait",
        "name": "Autumn Harvest Specials",
        "category": "Holidays",
        "orientation": "portrait",
        "canvas_width": 1080,
        "canvas_height": 1920,
        "background_color": "#3b1c0c",
        "description": "Warm mahogany and pumpkin amber vertical seasonal menu or fall festival poster.",
        "tags": ["autumn", "fall", "harvest", "thanksgiving", "portrait", "vertical"],
        "regions": [
            _circle(540, 220, 620, 1, "#9a3412", opacity=0.45),
            _rect(54, 54, 972, 1812, 2, "transparent", border="4px solid #f59e0b", radius=24),
            _text(100, 156, 880, 54, 3, "LIMITED TIME", font="Montserrat", size=28, weight=700, color="#fbbf24", align="center", letter_spacing="6px"),
            _text(100, 232, 880, 260, 4, "AUTUMN<br>HARVEST<br>SPECIALS", font="Cinzel", size=90, weight=700, color="#fff7ed", align="center", line_height="108%"),
            _line(280, 558, 520, 4, 5, "#f59e0b"),
            _rounded(110, 640, 860, 280, 3, "#542811", radius=22, border="2px solid #d97706"),
            _text(154, 690, 772, 180, 4, "<span style='color:#fde68a'>ROASTED BUTTERNUT SQUASH SOUP</span><br>Finished with toasted pepitas &amp; spiced cream.<br><b style='color:#fbbf24;font-size:40px'>$8.95 Bowl</b>", font="Georgia", size=30, weight=400, color="#ffedd5", align="center", line_height="140%"),
            _rounded(110, 968, 860, 280, 3, "#542811", radius=22, border="2px solid #d97706"),
            _text(154, 1018, 772, 180, 4, "<span style='color:#fde68a'>HERB-CRUSTED TURKEY DINNER</span><br>Garlic mash, stuffing, cranberry &amp; gravy.<br><b style='color:#fbbf24;font-size:40px'>$22.95 Plate</b>", font="Georgia", size=30, weight=400, color="#ffedd5", align="center", line_height="140%"),
            _rounded(110, 1296, 860, 280, 3, "#542811", radius=22, border="2px solid #d97706"),
            _text(154, 1346, 772, 180, 4, "<span style='color:#fde68a'>SPICED PUMPKIN CHEESECAKE</span><br>Gingersnap crust &amp; cinnamon whipped cream.<br><b style='color:#fbbf24;font-size:40px'>$9.50 Slice</b>", font="Georgia", size=30, weight=400, color="#ffedd5", align="center", line_height="140%"),
            _text(100, 1680, 880, 68, 5, "AVAILABLE OCTOBER – NOVEMBER", font="Montserrat", size=30, weight=700, color="#fbbf24", align="center", letter_spacing="3px"),
        ],
    },

    # ------------------------------------------------------------------
    # WAYFINDING & INFO (2)
    # ------------------------------------------------------------------
    {
        "id": "tpl_meeting_directional_portrait",
        "name": "Meeting Room Directional",
        "category": "Wayfinding & Info",
        "orientation": "portrait",
        "canvas_width": 1080,
        "canvas_height": 1920,
        "background_color": "#0f172a",
        "description": "High-contrast vertical event room directory and arrow directional sign.",
        "tags": ["wayfinding", "directional", "banquet", "meeting", "rooms", "portrait"],
        "regions": [
            _rect(0, 0, 1080, 270, 2, "#1e3a8a"),
            _line(0, 270, 1080, 8, 3, "#f59e0b"),
            _text(80, 72, 920, 120, 4, "TODAY'S<br>MEETINGS &amp; EVENTS", font="Oswald", size=68, weight=700, color="#ffffff", align="left", line_height="108%", letter_spacing="2px"),
            # Row 1
            _rounded(72, 344, 936, 260, 2, "#1e293b", radius=20, border="2px solid #334155"),
            _rounded(104, 384, 152, 180, 3, "#f59e0b", radius=16),
            _text(104, 428, 152, 90, 4, "&larr;", font="Arial", size=90, weight=700, color="#0f172a", align="center", line_height="100%"),
            _text(294, 386, 680, 180, 5, "<b>Table Mountain Room</b><br><span style='color:#93c5fd'>Leadership Summit</span><br><span style='color:#94a3b8;font-size:28px'>8:30 AM – 4:00 PM</span>", font="Montserrat", size=38, weight=600, color="#ffffff", align="left", line_height="135%"),
            # Row 2
            _rounded(72, 646, 936, 260, 2, "#1e293b", radius=20, border="2px solid #334155"),
            _rounded(104, 686, 152, 180, 3, "#3b82f6", radius=16),
            _text(104, 730, 152, 90, 4, "&rarr;", font="Arial", size=90, weight=700, color="#ffffff", align="center", line_height="100%"),
            _text(294, 688, 680, 180, 5, "<b>Sierra Ballroom</b><br><span style='color:#93c5fd'>Annual Banquet Dinner</span><br><span style='color:#94a3b8;font-size:28px'>5:30 PM – 10:00 PM</span>", font="Montserrat", size=38, weight=600, color="#ffffff", align="left", line_height="135%"),
            # Row 3
            _rounded(72, 948, 936, 260, 2, "#1e293b", radius=20, border="2px solid #334155"),
            _rounded(104, 988, 152, 180, 3, "#10b981", radius=16),
            _text(104, 1032, 152, 90, 4, "&uarr;", font="Arial", size=90, weight=700, color="#0f172a", align="center", line_height="100%"),
            _text(294, 990, 680, 180, 5, "<b>Butte Room</b><br><span style='color:#6ee7b7'>New Team Orientation</span><br><span style='color:#94a3b8;font-size:28px'>9:00 AM – 12:30 PM</span>", font="Montserrat", size=38, weight=600, color="#ffffff", align="left", line_height="135%"),
            _rounded(72, 1650, 936, 156, 3, "#1e293b", radius=18),
            _text(112, 1694, 856, 70, 4, "Need assistance? Visit the Banquet Office or Front Desk.", font="Montserrat", size=28, weight=500, color="#cbd5e1", align="center"),
        ],
    },
    {
        "id": "tpl_property_directory",
        "name": "Resort & Casino Directory",
        "category": "Wayfinding & Info",
        "orientation": "landscape",
        "canvas_width": 1920,
        "canvas_height": 1080,
        "background_color": "#111827",
        "description": "Structured two-column directory covering gaming, dining, hotel, and guest services.",
        "tags": ["directory", "map", "wayfinding", "hours", "amenities", "info"],
        "regions": [
            _rect(0, 0, 1920, 156, 2, "#1f2937"),
            _line(0, 156, 1920, 6, 3, "#f26f26"),
            _text(96, 40, 1200, 82, 4, "PROPERTY DIRECTORY", font="Oswald", size=70, weight=700, color="#ffffff", align="left", letter_spacing="4px"),
            _text(1320, 58, 504, 52, 4, "YOU ARE HERE &nbsp;•&nbsp; MAIN LOBBY", font="Montserrat", size=24, weight=700, color="#fb923c", align="right", letter_spacing="2px"),
            _rounded(96, 224, 836, 344, 2, "#1f2937", radius=20, border="2px solid #374151"),
            _text(140, 260, 748, 54, 3, "GAMING &amp; CLUB", font="Oswald", size=40, weight=700, color="#f26f26", align="left", letter_spacing="2px"),
            _text(140, 330, 748, 200, 4, "Slot Floor &amp; Table Games &nbsp;•&nbsp; Open 24/7<br>Players Club Desk &nbsp;•&nbsp; Center Floor<br>Cashier Cage &nbsp;•&nbsp; West Entrance<br>High Limit Lounge &nbsp;•&nbsp; North Wing", font="Arial", size=30, weight=400, color="#f3f4f6", align="left", line_height="155%"),
            _rounded(988, 224, 836, 344, 2, "#1f2937", radius=20, border="2px solid #374151"),
            _text(1032, 260, 748, 54, 3, "DINING &amp; BARS", font="Oswald", size=40, weight=700, color="#f59e0b", align="left", letter_spacing="2px"),
            _text(1032, 330, 748, 200, 4, "Grand Buffet &nbsp;•&nbsp; Thu – Sun<br>Deli &amp; Café &nbsp;•&nbsp; Daily 7 AM – 10 PM<br>Brewery &amp; Grill &nbsp;•&nbsp; East Wing<br>Center Bar &nbsp;•&nbsp; Live Music Weekends", font="Arial", size=30, weight=400, color="#f3f4f6", align="left", line_height="155%"),
            _rounded(96, 616, 836, 344, 2, "#1f2937", radius=20, border="2px solid #374151"),
            _text(140, 652, 748, 54, 3, "HOTEL &amp; BANQUETS", font="Oswald", size=40, weight=700, color="#38bdf8", align="left", letter_spacing="2px"),
            _text(140, 722, 748, 200, 4, "Lodge Front Desk &nbsp;•&nbsp; Breezeway East<br>Glass Elevators &nbsp;•&nbsp; Levels 1 – 2<br>Sierra &amp; Table Mountain Rooms &nbsp;•&nbsp; Upper<br>Pool &amp; Fitness Center &nbsp;•&nbsp; Lodge Level 1", font="Arial", size=30, weight=400, color="#f3f4f6", align="left", line_height="155%"),
            _rounded(988, 616, 836, 344, 2, "#1f2937", radius=20, border="2px solid #374151"),
            _text(1032, 652, 748, 54, 3, "GUEST SERVICES", font="Oswald", size=40, weight=700, color="#34d399", align="left", letter_spacing="2px"),
            _text(1032, 722, 748, 200, 4, "Restrooms &nbsp;•&nbsp; Main Hall &amp; West Wing<br>ATMs &amp; Ticket Redemption &nbsp;•&nbsp; All Entrances<br>Security &amp; Lost &amp; Found &nbsp;•&nbsp; North Desk<br>Valet &amp; Shuttle Pick-Up &nbsp;•&nbsp; Main Porte-Cochère", font="Arial", size=30, weight=400, color="#f3f4f6", align="left", line_height="155%"),
        ],
    },

    # ------------------------------------------------------------------
    # WELCOME & ANNOUNCEMENTS (2)
    # ------------------------------------------------------------------
    {
        "id": "tpl_now_hiring",
        "name": "Now Hiring / Careers",
        "category": "Welcome & Announcements",
        "orientation": "landscape",
        "canvas_width": 1920,
        "canvas_height": 1080,
        "background_color": "#064e3b",
        "description": "Crisp emerald and white careers display highlighting open positions and benefits.",
        "tags": ["hiring", "jobs", "careers", "hr", "announcement"],
        "regions": [
            _circle(1420, -160, 680, 1, "#047857", opacity=0.65),
            _rounded(104, 112, 340, 58, 3, "#10b981", radius=29),
            _text(104, 122, 340, 38, 4, "JOIN OUR TEAM", font="Montserrat", size=22, weight=700, color="#022c22", align="center", letter_spacing="3px"),
            _text(104, 210, 880, 250, 5, "WE'RE<br>HIRING!", font="Oswald", size=144, weight=700, color="#ffffff", align="left", line_height="96%"),
            _text(104, 520, 840, 220, 6, "Build your career in hospitality, gaming, dining, and IT. Competitive pay, full benefits, and growth opportunities from day one.", font="Arial", size=34, weight=400, color="#d1fae5", align="left", line_height="138%"),
            _rounded(104, 790, 740, 116, 4, "#ffffff", radius=20),
            _text(136, 822, 676, 56, 5, "APPLY ONLINE &nbsp;•&nbsp; CAREERS PAGE", font="Montserrat", size=30, weight=700, color="#065f46", align="center", letter_spacing="2px"),
            _rounded(1060, 120, 756, 840, 2, "#ffffff", radius=28),
            _text(1120, 178, 636, 62, 3, "OPEN POSITIONS", font="Oswald", size=48, weight=700, color="#065f46", align="left", letter_spacing="2px"),
            _line(1120, 248, 636, 4, 4, "#10b981"),
            _text(1120, 290, 636, 360, 5, "• Table Games Dealers<br>• Culinary &amp; Prep Cooks<br>• Food &amp; Beverage Servers<br>• Hotel Front Desk Agents<br>• Security Officers<br>• Facilities &amp; Maintenance", font="Montserrat", size=34, weight=600, color="#1f2937", align="left", line_height="165%"),
            _rounded(1120, 708, 636, 196, 3, "#ecfdf5", radius=18, border="2px solid #6ee7b7"),
            _text(1152, 744, 572, 126, 4, "<b style='color:#065f46'>GREAT BENEFITS</b><br>Medical, Dental &amp; Vision &nbsp;•&nbsp; 401(k) Match<br>Paid Time Off &nbsp;•&nbsp; Meal Discounts", font="Arial", size=26, weight=400, color="#064e3b", align="center", line_height="148%"),
        ],
    },
    {
        "id": "tpl_guest_welcome_wifi",
        "name": "Guest Welcome & Amenities",
        "category": "Welcome & Announcements",
        "orientation": "landscape",
        "canvas_width": 1920,
        "canvas_height": 1080,
        "background_color": "#1e293b",
        "description": "Warm slate and gold welcome screen with guest Wi-Fi details and key hours.",
        "tags": ["welcome", "wifi", "hotel", "guests", "info"],
        "regions": [
            _rect(0, 0, 1920, 20, 2, "#f26f26"),
            _rect(0, 1060, 1920, 20, 2, "#f26f26"),
            _text(120, 160, 1680, 56, 3, "WELCOME TO", font="Montserrat", size=30, weight=600, color="#fbbf24", align="center", letter_spacing="8px"),
            _text(120, 232, 1680, 160, 4, "YOUR PROPERTY NAME", font="Cinzel", size=92, weight=700, color="#ffffff", align="center", letter_spacing="4px"),
            _line(660, 404, 600, 4, 5, "#f26f26"),
            _text(220, 444, 1480, 80, 6, "We're glad you're here. Enjoy gaming, dining, live entertainment, and comfort.", font="Georgia", size=36, weight=400, color="#cbd5e1", align="center", style="italic"),
            _rounded(160, 594, 500, 320, 3, "#0f172a", radius=24, border="2px solid #334155"),
            _text(196, 646, 428, 220, 4, "<span style='color:#fbbf24;font-size:24px;letter-spacing:3px'>GUEST WI-FI</span><br><br><b>Network:</b><br>GuestWiFi<br><span style='color:#94a3b8;font-size:24px'>No password required</span>", font="Montserrat", size=32, weight=500, color="#ffffff", align="center", line_height="132%"),
            _rounded(710, 594, 500, 320, 3, "#0f172a", radius=24, border="2px solid #334155"),
            _text(746, 646, 428, 220, 4, "<span style='color:#fbbf24;font-size:24px;letter-spacing:3px'>HOTEL</span><br><br><b>Check-Out:</b> 11:00 AM<br><b>Pool:</b> 8 AM – 10 PM<br><span style='color:#94a3b8;font-size:24px'>Dial 0 for Front Desk</span>", font="Montserrat", size=30, weight=500, color="#ffffff", align="center", line_height="140%"),
            _rounded(1260, 594, 500, 320, 3, "#0f172a", radius=24, border="2px solid #334155"),
            _text(1296, 646, 428, 220, 4, "<span style='color:#fbbf24;font-size:24px;letter-spacing:3px'>SHUTTLE</span><br><br><b>Runs Daily</b><br>Every 30 Minutes<br><span style='color:#94a3b8;font-size:24px'>Main Lobby Entrance</span>", font="Montserrat", size=30, weight=500, color="#ffffff", align="center", line_height="140%"),
        ],
    },
]


_CACHED_CATALOG: Optional[Dict[str, Any]] = None


def get_layout_templates() -> Dict[str, Any]:
    """Return all built-in layout templates with every region sanitized."""
    global _CACHED_CATALOG
    if _CACHED_CATALOG is not None:
        return _CACHED_CATALOG

    sanitized_templates: List[Dict[str, Any]] = []
    for tpl in _RAW_TEMPLATES:
        clean = dict(tpl)
        clean["regions"] = [sanitize.sanitize_region(r) for r in tpl.get("regions", [])]
        sanitized_templates.append(clean)

    _CACHED_CATALOG = {
        "categories": list(CATEGORIES),
        "templates": sanitized_templates,
    }
    return _CACHED_CATALOG
