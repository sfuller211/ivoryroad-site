#!/usr/bin/env python3
"""
Ivory Road static site builder.

No dependencies. Python 3 only. Run:  python3 build.py
Output goes to dist/ and is ready to upload to Cloudflare Pages as-is.

URL paths deliberately mirror the old Shopify site so the move reads to Google
as a hosting change rather than a site move:
    /blogs/real-talk-articles/<slug>/
    /pages/<handle>/
"""
import csv, html, json, os, re, shutil, struct, sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent
EXPORT = ROOT / "_export"
CONTENT = ROOT / "content" / "pages"
FUNNEL  = ROOT / "content" / "funnel"
STATIC = ROOT / "static"
DIST = ROOT / "dist"

SITE = "https://www.ivoryroad.shop"
DEFAULT_OGIMAGE = "/static/images/share-default.jpg"  # 1200x630, add this file to turn on link previews
BLOG = "/blogs/real-talk-articles"

# ---------------------------------------------------------------- funnel
# Standalone Real Talk conversion pages. No site chrome, noindex, not in sitemap.
#
# Cloudflare Web Analytics has no custom events and does not log query strings,
# so the funnel is measured entirely by PAGEVIEWS PER PATH. Every step is its own
# URL. Do not collapse these into one path with UTMs; the UTMs are invisible.
#
#   /rt-ig/ /rt-fb/ ...  landing, one per social ACCOUNT per platform
#   /rt/                 landing, catch-all for email signatures and print
#   /rt/thanks/          signup confirmed (Sender redirects here)
#   /go/amazon/          outbound Amazon click
#
# Sender embedded form.
# Sender renders its forms with their own script, so there is no POST endpoint
# to fill in here. The fields, labels, button text, required flags and the
# post-submit redirect to /rt/thanks/ all live in Sender's form builder.
# Both IDs come from Sender > Forms > Publishing settings.
SENDER_ACCOUNT = "7ecfcf84083377"
SENDER_FORM_ID = "erkw82"

# Real Talk Tools form. SECOND form on the SAME landing page, feeding its own
# group and its own sequence. Someone who wants both guides fills in both boxes
# and ends up on both lists, which is fine and expected.
# Set this to the form id from Sender > Forms. While it is blank the landing
# page still builds so the layout can be checked, but the Tools box will have
# no form in it.
TOOLS_FORM_ID = "dL946W"

AMAZON_URL    = ("https://www.amazon.com/dp/1970494050"
                 "?maas=maas_adg_6B1C3F4C5ADAC1BBFDFBBF0FB3CD2B71_afap_abs"
                 "&ref_=aa_maas&tag=maas")
                     # Real Talk student book. The other three are surfaced by
                     # the A+ content on that listing.
                     #
                     # CORRECTED Sep 25 2026. This previously carried a comment
                     # saying "plain URL only, never an Associates tag: Amazon
                     # prohibits Special Links in email." That warning was about
                     # the ASSOCIATES affiliate programme and was wrongly applied
                     # here. Amazon Attribution is a separate measurement
                     # programme with no commission, and Amazon's own guide lists
                     # Email as one of its six supported channels alongside
                     # Search, Social, Display, Video and third-party affiliate.
                     # The maas= parameters below are Attribution, not Associates.
                     # Verified against advertising.amazon.com, not from memory.
CARDS_URL     = "https://payhip.com/b/DBwq3"
                     # Real Talk Conversation Cards, $7.99. Highest margin thing
                     # in the funnel: we keep nearly all of it, versus a royalty
                     # on the books. Linked from /rt/thanks/ via /go/cards/.

# Every Amazon button on the site routes through one of these instead of linking
# to amazon.com directly, so the click is a pageview Cloudflare can count.
# /go/amazon/ above stays as it is: it is the generic one, already printed in
# email and on the landing page, and it still lands on the student book.
#
# The slug, not the ASIN, is what shows up in the Cloudflare pageview report, so
# the slugs are named after the book. Adding a title means adding a row here and
# pointing the button at /go/amazon/<slug>/.
# Amazon Attribution tags, one per Real Talk book. Full list with campaign and
# ad group ids: 02 Projects/KDP Royalty Tracking/[C] Amazon Attribution Tags - Live.md
#
# These are maas= Attribution parameters. They are NOT Associates Special Links;
# Attribution is a separate programme for measuring your own external traffic.
# They go only on the per-book /go/amazon/<slug>/ redirects, which are used by
# website buttons and social landing pages.
#
# The generic /go/amazon/ is tagged too. It is printed in Email 5 of the Sender
# sequence, and Attribution explicitly supports email, so there is nothing to
# avoid. Do not "fix" it back to a plain URL.
#
# UPDATED Oct 10 2026: these four are now the 'Website - ivoryroad.shop' ad groups (publisher TikTok, only because Amazon has no website option). Real TikTok keeps its own tags. OLD NOTE: these four were the TikTok ivoryroadshop ad groups, because
# Amazon's publisher list has no website or "other" option. Until per-surface
# redirects ship, read them as "all tagged traffic from our own site", not as
# TikTok. Cloudflare per-path pageviews are what tell you the real surface.
AMAZON_TAGS = {
    "student":      "6B1C3F4C5ADAC1BBFDFBBF0FB3CD2B71",
    "workbook":     "82068FEE6C4D6756320DC4FDCF60E617",
    "parent-guide": "0985AB7FD12358FA7C0F74F48C9561AD",
    "leader-guide": "ED59AC583630571A05B01E751B36D8A5",
}

def amazon_dest(slug, asin):
    """Tagged URL for the four Real Talk books, plain URL for everything else."""
    if slug == "payhip-series":   # series page; bare /dp/ opens the Kindle edition
        return "https://www.amazon.com/dp/" + asin + "?binding=paperback"
    tag = AMAZON_TAGS.get(slug)
    if not tag:
        return "https://www.amazon.com/dp/" + asin
    return ("https://www.amazon.com/dp/" + asin
            + "?maas=maas_adg_" + tag + "_afap_abs&ref_=aa_maas&tag=maas")

GO_AMAZON = [
    ("student",             "1970494050"),
    ("workbook",            "1970494077"),
    ("parent-guide",        "1970494085"),
    ("leader-guide",        "1970494093"),
    ("payhip-series",       "B0H2SPNRYY"),   # Payhip Real Talk page button (Oct 3 2026): Amazon series page
    ("rd-pickup-truck",     "B0CQF5PRPP"),
    ("rd-classic-cars",     "B0CGT64CRZ"),
    ("rd-falling-leaves",   "B0CLP5YYTG"),
    ("rd-winter-fun",       "B0CJXDSJQJ"),
    ("rd-bold-blooms",      "B0D7N4PP5H"),
    ("rd-cozy-country",     "B0DFY1L76J"),
    ("rd-tale-of-two",      "B0CTHJZFH2"),
    ("rd-enchanted-realms", "B0CP2V93L2"),
    ("rd-toddlers-animals", "B0CJXGYFCV"),
    ("rd-animal-kingdom",   "B0CJXDRWDQ"),
]

# Sender's loader, copied verbatim from their Publishing settings page and left
# unformatted on purpose: it is full of braces, so it must never go through
# .format(). The account id is swapped in with .replace() at build time.
# This goes on the funnel pages ONLY. Sender tells you to put it on every page;
# there is one form on one page, so site-wide would put a third-party script on
# all 41 pages for no reason and make the privacy page wrong again.
SENDER_SCRIPT = """<!-- Sender form loader. Funnel landings only. -->
<script>
  (function (s, e, n, d, er) {
    s['Sender'] = er;
    s[er] = s[er] || function () {
      (s[er].q = s[er].q || []).push(arguments)
    }, s[er].l = 1 * new Date();
    s[er].on = function(event, callback) {
      s[er].listeners = s[er].listeners || {};
      (s[er].listeners[event] = s[er].listeners[event] || []).push(callback);
    };
    var a = e.createElement(n),
        m = e.getElementsByTagName(n)[0];
    a.async = 1;
    a.src = d;
    m.parentNode.insertBefore(a, m)
  })(window, document, 'script', 'https://cdn.sender.net/accounts_resources/universal.js', 'sender');
  sender('SENDER_ACCOUNT_ID')
</script>"""

# One landing path per BRAND per platform. Same page, different URL. Cloudflare
# does not log query strings, so pageviews on each path ARE the attribution.
#
# Prefix = the brand of the CONTENT the visitor just saw, NOT the account it was
# posted from. On YouTube the link lives in each video's description and on
# Pinterest in each pin, so one account can carry links for several brands. A
# Ruby Doodle video on the @ivoryroadshop channel uses /rd-yt; a Real Talk video
# on that same channel uses /rt-yt. Only TikTok and Instagram collapse brand and
# account into one, because there the link is the bio and there is only one.
#
#   rt Real Talk  |  ir Ivory Road  |  rd Ruby Doodle
#   ig instagram | fb facebook | tt tiktok | pin pinterest | yt youtube
#
# All of these embed the same Sender form, so Sender itself cannot tell them
# apart. Only Cloudflare can, and only by path.
#
# NOT here: Ruby Doodle. Those paths point at their OWN page (RD_LANDINGS
# below), never this one. This page opens with "He says he's fine" and is about
# a teenage son; a coloring book follower is the wrong audience for it.
FUNNEL_LANDINGS = [
    "rt",                                          # catch-all: signatures, print, anything unlabelled
    "rt-ig", "rt-fb", "rt-tt", "rt-pin", "rt-yt",  # Real Talk content, wherever it posts from
    "ir-ig", "ir-fb", "ir-tt", "ir-pin", "ir-yt",  # Ivory Road brand content
    "rt-payhip",                                   # Payhip store banner button (Oct 3 2026)
]

# Ruby Doodle funnel. Added Oct 2 2026. Same mechanics as Real Talk: one path
# per platform, pageviews per path are the attribution, and the same browser
# script writes the path into the Sender form's hidden Source field.
# Prefix rd = Ruby Doodle CONTENT, wherever it is posted from. The @rubydoodlebooks
# accounts on Instagram, TikTok, YouTube, Pinterest and Facebook all use these.
#
# Own Sender form, own group ("Ruby Doodle"). No welcome sequence yet, so
# /rd/thanks/ is the delivery: it hands over the PDF directly.
RD_FORM_ID = "eZ6jyJ"   # Sender > Forms > Ruby Doodle signup (group: Ruby Doodle, redirect /rd/thanks/)
RD_LANDINGS = [
    "rd",                                          # catch-all: email, print, anything unlabelled
    "rd-ig", "rd-fb", "rd-tt", "rd-pin", "rd-yt",
    "rd-payhip",                                   # Payhip store banner button (Oct 3 2026)
    "rd-book",                                      # QR code on the book thank-you insert (Oct 3 2026)
]

# Payhip destinations for Ruby Doodle. The thanks page offers the Cars & Truck
# bundle (Classic Cars + The Pickup Truck, the two best sellers, Scott's call
# Oct 3 2026). The shop link goes to the Ruby Doodle collection only, so no
# Real Talk products show up for a coloring book buyer.
RD_GO = [
    ("rd-bundle", "Taking you to the Cars &amp; Truck bundle", "https://payhip.com/b/O4zcP"),
    ("rd-shop",   "Taking you to the Ruby Doodle shop",
                  "https://payhip.com/IvoryRoadDigitalShop/collection/ruby-doodle"),
    # Welcome email links (Oct 5 2026). Same destinations as above, separate paths
    # so Cloudflare separates email clicks from thanks-page clicks.
    ("rd-email-bundle", "Taking you to the Cars &amp; Truck bundle", "https://payhip.com/b/O4zcP"),
    ("rd-email-shop",   "Taking you to the Ruby Doodle shop",
                  "https://payhip.com/IvoryRoadDigitalShop/collection/ruby-doodle"),
]

def build_rd_funnel():
    if not (FUNNEL / "rd-landing.html").exists():
        print("  !! no rd-landing.html, skipping Ruby Doodle funnel"); return
    if not RD_FORM_ID:
        print("  ** funnel: RD_FORM_ID is blank, so the Ruby Doodle landing page")
        print("     will render without a signup form.")
    loader = SENDER_SCRIPT.replace("SENDER_ACCOUNT_ID", SENDER_ACCOUNT)
    landing = (FUNNEL / "rd-landing.html").read_text(encoding="utf-8")
    for path in RD_LANDINGS:
        write([path], landing.replace("{{SENDER_SCRIPT}}", loader)
                             .replace("{{RD_FORM_ID}}", RD_FORM_ID)
                             .replace("{{SOURCE}}", path))
    write(["rd", "thanks"], (FUNNEL / "rd-thanks.html").read_text(encoding="utf-8"))
    # Outbound Payhip clicks, routed through our own pages so Cloudflare counts them.
    go_rd = (FUNNEL / "go-rd.html").read_text(encoding="utf-8")
    for slug, title, url in RD_GO:
        write(["go", slug], go_rd.replace("{{TITLE}}", title).replace("{{URL}}", url))
    print("  funnel: {} Ruby Doodle landings + /rd/thanks/ + {} /go/ links"
          .format(len(RD_LANDINGS), len(RD_GO)))

# Hidden per-book Pinterest landing pages (added Nov 2 2026). Same idea as the
# rd-* funnel pages: standalone, noindex, not linked from the site, not in the
# sitemap. One page per book at /ruby-doodle/<slug>/ with both buying options.
# Each button goes through its own /go/ page so Cloudflare counts the clicks.
# To make a page public later: remove the noindex meta in content/funnel/rd-book.html,
# add the path to the sitemap, and link it from /pages/ruby-doodle/.
RD_BOOKS = [
    # slug, title, cover image, blurb, Payhip URL, Amazon ASIN
    ("classic-cars", "Classic Cars Around the World", "/static/images/rd-cover-classic-cars.jpg",
     "20 detailed illustrations, from sleek European models to rugged American classics. Travel the globe one page at a time.",
     "https://payhip.com/b/7OLIQ", "B0CGT64CRZ"),
    ("pickup-truck", "The Pickup Truck", "/static/images/rd-cover-pickup-truck.jpg",
     "26 hand-crafted illustrations of iconic pickups, from pre-war workhorses to the late 1980s. Our bestseller by a wide margin.",
     "https://payhip.com/b/E1Bgy", "B0CQF5PRPP"),
    ("falling-leaves", "Falling Leaves & Cozy Scenes", "/static/images/rd-cover-falling-leaves.jpg",
     "40 autumn coloring pages plus 20 activity pages. Golden forests, crackling fireplaces, and peaceful outdoor charm.",
     "https://payhip.com/b/T9E0l", "B0CLP5YYTG"),
    ("winter-fun", "Winter Fun", "/static/images/rd-cover-winter-fun.jpg",
     "30 winter coloring pages plus 17 activity pages of mazes, word searches, and writing prompts. Made for snow days.",
     "https://payhip.com/b/NbhBd", "B0CJXDSJQJ"),
    ("bold-blooms", "Bold Blooms", "/static/images/rd-cover-bold-blooms.jpg",
     "50 large-print single flowers, each labeled with its name. Simple and bold, easy on the eyes, lovely to give.",
     "https://payhip.com/b/gN8Vb", "B0D7N4PP5H"),
    ("cozy-country", "Cozy Country Charm", "/static/images/rd-cover-cozy-country.jpg",
     "40 peaceful country scenes. Farmhouses, cozy porches, and the quiet of simple rural living.",
     "https://payhip.com/b/NM0BG", "B0DFY1L76J"),
    ("tale-of-two", "Tale of Two", "/static/images/rd-cover-tale-of-two.jpg",
     "40 illustrations of unlikely animal friendships. A lion cub and a baby deer. A turtle and a bird. Warm and a little whimsical.",
     "https://payhip.com/b/REnX9", "B0CTHJZFH2"),
    ("enchanted-realms", "Enchanted Realms", "/static/images/rd-cover-enchanted-realms.jpg",
     "50 illustrations of medieval castles, noble knights, and mythical dragons. For anyone who still believes in the magic of old.",
     "https://payhip.com/b/q7H0j", "B0CP2V93L2"),
    ("toddlers-animals", "Toddlers Animal Coloring Book", "/static/images/rd-cover-toddlers-animals.jpg",
     "35 playful animals with bold, simple outlines, and bilingual English and Spanish vocabulary on every page.",
     "https://payhip.com/b/YVZJH", "B0CJXGYFCV"),
    ("animal-kingdom", "Animal Kingdom Adventures", "/static/images/rd-cover-animal-kingdom.jpg",
     "100 animals from jungles, savannas, forests, and oceans. Bold, toddler-sized outlines made for little hands.",
     "https://payhip.com/b/H5Sq3", "B0CJXDRWDQ"),
]

def build_rd_books():
    tpl = FUNNEL / "rd-book.html"
    if not tpl.exists():
        print("  !! no rd-book.html, skipping Ruby Doodle book pages"); return
    tpl_html = tpl.read_text(encoding="utf-8")
    go_rd = (FUNNEL / "go-rd.html").read_text(encoding="utf-8")
    for slug, title, cover, blurb, payhip, asin in RD_BOOKS:
        write(["ruby-doodle", slug],
              tpl_html.replace("{{TITLE}}", html.escape(title))
                      .replace("{{DESC}}", html.escape(blurb, quote=True))
                      .replace("{{COVER}}", cover)
                      .replace("{{BLURB}}", html.escape(blurb))
                      .replace("{{SLUG}}", "rd-" + slug))
        write(["go", "rd-" + slug + "-pdf"],
              go_rd.replace("{{TITLE}}", "Taking you to the PDF download").replace("{{URL}}", payhip))
        write(["go", "rd-" + slug + "-print"],
              go_rd.replace("{{TITLE}}", "Taking you to Amazon").replace("{{URL}}", "https://www.amazon.com/dp/" + asin))
    print("  Ruby Doodle book pages: {} (hidden, 2 /go/ links each)".format(len(RD_BOOKS)))

def build_funnel():
    """Write the standalone funnel pages. Deliberately excluded from sitemap.xml."""
    if not FUNNEL.exists():
        print("  !! no content/funnel/, skipping funnel"); return
    missing = [n for n, v in (("SENDER_ACCOUNT", SENDER_ACCOUNT),
                              ("SENDER_FORM_ID", SENDER_FORM_ID),
                              ("AMAZON_URL", AMAZON_URL),
                              ("CARDS_URL", CARDS_URL)) if not v]
    if missing:
        print("  ** funnel: {} still blank in build.py".format(", ".join(missing)))
    if not TOOLS_FORM_ID:
        print("  ** funnel: TOOLS_FORM_ID is blank, so the Real Talk Tools box on")
        print("     the landing page will render without a signup form.")

    loader = SENDER_SCRIPT.replace("SENDER_ACCOUNT_ID", SENDER_ACCOUNT)
    landing = (FUNNEL / "landing.html").read_text(encoding="utf-8")
    for path in FUNNEL_LANDINGS:
        # {{SOURCE}} is the path itself. It ends up in the Sender form's hidden
        # Source field, so the channel is stored on the subscriber rather than
        # only counted as a pageview. See the long comment in landing.html.
        write([path], landing.replace("{{SENDER_SCRIPT}}", loader)
                             .replace("{{SENDER_FORM_ID}}", SENDER_FORM_ID)
                             .replace("{{TOOLS_FORM_ID}}", TOOLS_FORM_ID)
                             .replace("{{SOURCE}}", path))

    write(["rt", "tools-thanks"], (FUNNEL / "tools-thanks.html").read_text(encoding="utf-8"))
    write(["rt", "thanks"], (FUNNEL / "thanks.html").read_text(encoding="utf-8"))
    go_amazon = (FUNNEL / "go-amazon.html").read_text(encoding="utf-8")
    write(["go", "amazon"], go_amazon.replace("{{AMAZON_URL}}", AMAZON_URL))
    for slug, asin in GO_AMAZON:
        write(["go", "amazon", slug],
              go_amazon.replace("{{AMAZON_URL}}", amazon_dest(slug, asin)))
    write(["go", "cards"], (FUNNEL / "go-cards.html")
          .read_text(encoding="utf-8").replace("{{CARDS_URL}}", CARDS_URL))

    print("  funnel: {} landings (2 forms each) + /rt/thanks/ + /rt/tools-thanks/"
          " + /go/amazon/ ({} destinations) + /go/cards/"
          .format(len(FUNNEL_LANDINGS), len(GO_AMAZON) + 1))

# ---------------------------------------------------------------- pages
# (output path, fragment file, <title>, meta description)
PAGES = [
    ("",                      "home.html",           "Real Talk: Faith-Based Books for Teen Boys | Ivory Road",
     "Home of Real Talk, faith-based books helping teen boys grow in identity, confidence and faith, and Ruby Doodle coloring books. Free guides for families."),
    ("pages/real-talk",       "real-talk.html",      "Real Talk | Faith-Based Books for Teen Boys | Ivory Road",
     "Faith-based books helping teen boys grow in identity, confidence, character and everyday faith. For parents, family, mentors, and gifts."),
    ("pages/for-parents",     "for-parents.html",    "For Parents | Real Talk | Ivory Road",
     "Teen boys get quiet and hard to read. Real Talk is a faith-based book series that helps you stay connected and gives him something to work through on his own."),
    ("pages/for-teen-guys",   "for-teen-guys.html",  "For Teen Guys | Real Talk | Ivory Road",
     "Not a textbook. Not a lecture. Real Talk is a faith-based book for teen guys about identity, emotions, and the stuff that is hard to say out loud."),
    ("pages/for-leaders",     "for-leaders.html",    "For Youth Leaders | Real Talk Small Group Curriculum",
     "Real Talk small group curriculum for youth leaders: twelve session outlines, discussion questions, and facilitator notes for leading teen guys."),
    ("pages/ruby-doodle",     "ruby-doodle.html",    "Ruby Doodle Coloring Books | Ivory Road",
     "Ruby Doodle coloring books for adults and kids who like to slow down. Seasonal scenes, classic cars, animals, and large print designs, in print and digital."),
    ("pages/free-guides",     "free-guides.html",    "Free Downloads | Ivory Road",
     "Three free downloads: a Real Talk guide for parents of teen boys, a Real Talk guide for teen guys, and 20 Ruby Doodle coloring pages. No purchase needed."),
    ("pages/hearts-and-home", "hearts-and-home.html","Hearts & Home: Free Guide for Parents | Ivory Road",
     "A free guide for parents of teen boys. Practical, faith-based ideas to help you connect with your son in real, everyday moments at home."),
    ("pages/real-talk-tools", "real-talk-tools.html","Real Talk Tools | Free Guide for Teen Guys | Ivory Road",
     "A free set of reflection prompts and tools for teen guys figuring things out. Built from the Real Talk book series. Free download, no purchase needed."),
    ("pages/about-us",        "about-us.html",       "About Ivory Road",
     "Ivory Road is a small family brand run by Scott and Melody Fuller. We make the Real Talk books for teen boys and the Ruby Doodle coloring books."),
    ("pages/contact",         "contact.html",        "Contact | Ivory Road", "Contact Ivory Road with questions about the Real Talk books for teen boys, Ruby Doodle coloring books, or an order. Email us at hello@ivoryroad.shop."),
    ("pages/privacy-policy",  "privacy.html",        "Privacy Policy | Ivory Road", "How Ivory Road collects, uses, and protects your information when you visit our site, download a free guide, or sign up for our emails."),
    ("pages/real-talk-review", "real-talk-review.html", "Leave a Review | Real Talk | Ivory Road",
     "Read a Real Talk book? Leave an honest Amazon review. It takes about two minutes and helps other parents and leaders find the series."),
    ("pages/ruby-doodle-review", "ruby-doodle-review.html", "Leave a Review | Ruby Doodle | Ivory Road",
     "Colored a Ruby Doodle book? Leave an honest Amazon review. It takes about two minutes and helps other colorers find books they will enjoy."),
]

NAV = [
    ("Real Talk",  "/pages/real-talk"),
    ("Ruby Doodle","/pages/ruby-doodle"),
    ("Articles",   BLOG + "/"),
    ("Free Downloads","/pages/free-guides"),
    ("About",      "/pages/about-us"),
]

# Topic assigned to each article, used for the filter on the Articles page.
ARTICLE_TOPICS = {
    "why-we-created-real-talk":                    "Behind the Series",
    "real-talk-for-teen-girls-is-coming":           "Behind the Series",
    "hidden-signs-teen-boy-insecurity":             "Confidence & Identity",
    "teen-boy-courage-what-fear-looks-like":        "Confidence & Identity",
    "teen-son-feels-different-uniqueness":          "Confidence & Identity",
    "why-teen-boys-wear-masks":                     "Confidence & Identity",
    "what-makes-a-man-what-teen-son-believes":      "Confidence & Identity",
    "what-god-thinks-about-teen-boys":              "Faith",
    "everyday-faith-teen-boys-what-parents-can-do": "Faith",
    "teen-boys-prayer-why-they-go-silent":          "Faith",
    "teen-son-anger-emotional-signals":             "Anger & Emotions",
    "teen-son-replaying-mistakes-shame":            "Anger & Emotions",
    "teen-boy-failure-what-hes-carrying":           "Anger & Emotions",
    "why-teen-boys-blow-up-over-small-things":      "Anger & Emotions",
    "what-to-do-after-teen-son-blowup":             "Anger & Emotions",
    "teen-boy-conflict-whats-really-happening":     "Friends & Relationships",
    "when-teen-son-feels-alone-what-parents-miss":  "Communication",
    "when-teen-son-feels-alone":                    "Communication",
    "stay-connected-teen-son-goes-quiet":           "Communication",
    "small-signs-teen-son-opening-up":              "Communication",
}
# Filter chips on the Articles page, in display order. Written in the language a
# parent uses about the problem, not the language the books use about the chapter.
# "Behind the Series" is deliberately absent: those articles are about Real Talk
# itself, so they stay in All rather than taking a filter slot.
TOPIC_ORDER = ["Communication", "Anger & Emotions", "Confidence & Identity",
               "Friends & Relationships", "Faith"]

# Secondary navigation shown on every Real Talk page, mirroring the live site.
SUBNAV = [
    ("Real Talk",     "/pages/real-talk"),
    ("For Parents",   "/pages/for-parents"),
    ("For Teen Guys", "/pages/for-teen-guys"),
    ("For Leaders",   "/pages/for-leaders"),
    ("Free Downloads","/pages/free-guides"),
    ("Articles",      BLOG + "/"),
]

# ---------------------------------------------------------------- structured data
ORG = {
    "@type": "Organization",
    "@id": SITE + "#organization",
    "name": "Ivory Road",
    "url": SITE + "/",
    "email": "hello@ivoryroad.shop",
    "logo": {"@type": "ImageObject", "url": SITE + "/static/images/ivory-road-logo.png"},
    "sameAs": [
        "https://www.instagram.com/ivoryroadshop",
        "https://www.facebook.com/ivoryroadshop",
        "https://www.pinterest.com/ivoryroadshop/",
        "https://www.tiktok.com/@ivoryroadshop",
        "https://www.youtube.com/@ivoryroadshop",
    ],
}

AUTHOR = {"@type": "Person", "name": "Dr. Scott Fuller",
          "@id": SITE + "#dr-scott-fuller", "jobTitle": "Author"}

# Real books, so Book schema is accurate. No price or availability: nothing is sold on
# this site, and a stale price is worse than no price.
REAL_TALK_BOOKS = [
    ("Real Talk: Becoming Who God Made You to Be", "1970494050",
     "A Christian guide for teen boys on confidence, identity, and faith."),
    ("Real Talk Workbook", "1970494077",
     "The companion workbook, following the student book chapter by chapter."),
    ("Real Talk Parent Guide", "1970494085",
     "A practical guide for parents of teenage boys."),
    ("Real Talk Small Group Leader Guide", "1970494093",
     "A twelve session discipleship guide for youth leaders."),
]

def books_schema():
    items = []
    for i, (name, isbn, desc) in enumerate(REAL_TALK_BOOKS, 1):
        items.append({
            "@type": "ListItem", "position": i,
            "item": {"@type": "Book", "name": name, "isbn": isbn,
                     "description": desc, "author": AUTHOR,
                     "inLanguage": "en", "bookFormat": "https://schema.org/Paperback",
                     "publisher": {"@type": "Organization", "name": "Ivory Road Resources"},
                     "url": "https://www.amazon.com/dp/" + isbn},
        })
    return {"@context": "https://schema.org", "@type": "ItemList",
            "name": "The Real Talk Series", "itemListElement": items}

def home_schema():
    return {"@context": "https://schema.org", "@graph": [
        ORG,
        {"@type": "WebSite", "@id": SITE + "#website", "url": SITE + "/",
         "name": "Ivory Road", "publisher": {"@id": SITE + "#organization"},
         "inLanguage": "en"},
    ]}

def article_schema(a, url, desc):
    return {"@context": "https://schema.org", "@graph": [
        {"@type": "Article",
         "headline": a["title"][:110],
         "description": desc,
         "image": SITE + a["img"],
         "datePublished": a["published"],
         "dateModified": a["published"],
         "author": AUTHOR,
         "publisher": {"@id": SITE + "#organization"},
         "mainEntityOfPage": {"@type": "WebPage", "@id": SITE + url},
         "isPartOf": {"@type": "Blog", "@id": SITE + BLOG + "/",
                      "name": "Real Talk Articles"},
         "inLanguage": "en"},
        {"@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "Home", "item": SITE + "/"},
            {"@type": "ListItem", "position": 2, "name": "Real Talk Articles",
             "item": SITE + BLOG + "/"},
            {"@type": "ListItem", "position": 3, "name": a["title"]},
        ]},
    ]}

def jsonld(obj):
    if not obj:
        return ""
    txt = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    txt = txt.replace("</", "<\\/")   # never let a closing tag escape the script block
    return '<script type="application/ld+json">' + txt + '</script>\n'

# ---------------------------------------------------------------- image dimensions
_DIMS = {}

def image_size(path):
    """Intrinsic width and height, PNG and JPEG, no third-party libraries."""
    if path in _DIMS:
        return _DIMS[path]
    size = None
    try:
        with open(path, "rb") as fh:
            head = fh.read(26)
            if head[:8] == b"\x89PNG\r\n\x1a\n":
                size = struct.unpack(">II", head[16:24])
            elif head[:2] == b"\xff\xd8":
                fh.seek(2)
                while True:
                    b = fh.read(1)
                    while b and b != b"\xff":
                        b = fh.read(1)
                    marker = fh.read(1)
                    while marker == b"\xff":
                        marker = fh.read(1)
                    if not marker:
                        break
                    if marker[0] in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6,
                                     0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                        fh.read(3)
                        h, w = struct.unpack(">HH", fh.read(4))
                        size = (w, h)
                        break
                    seg = struct.unpack(">H", fh.read(2))[0]
                    fh.seek(seg - 2, 1)
    except Exception:
        size = None
    _DIMS[path] = size
    return size

def fix_images(page_html):
    """Add width, height, loading and decoding to any img that is missing them."""
    counter = {"n": 0}

    def repl(m):
        tag = m.group(0)
        counter["n"] += 1
        src = re.search(r'src="([^"]+)"', tag)
        if src and "width=" not in tag and src.group(1).startswith("/static/images/"):
            f = DIST / src.group(1).lstrip("/")
            dims = image_size(f)
            if dims:
                tag = tag[:-1].rstrip() + ' width="{}" height="{}">'.format(*dims)
        if "loading=" not in tag:
            # the logo and the first content image are above the fold; never lazy those
            mode = "eager" if counter["n"] <= 2 else "lazy"
            tag = tag[:-1].rstrip() + ' loading="{}">'.format(mode)
        if "decoding=" not in tag:
            tag = tag[:-1].rstrip() + ' decoding="async">'
        return tag

    return re.sub(r"<img\b[^>]*>", repl, page_html)

# Pages that carry the Real Talk secondary nav.
SUBNAV_PAGES = {
    "pages/real-talk", "pages/for-parents", "pages/for-teen-guys",
    "pages/for-leaders", "pages/free-guides", "pages/hearts-and-home",
    "pages/real-talk-tools",
}

FOOTER = [
    ("Real Talk", [("Real Talk Series","/pages/real-talk"),("For Parents","/pages/for-parents"),
                   ("For Teen Guys","/pages/for-teen-guys"),("For Leaders","/pages/for-leaders"),
                   ("Free Downloads","/pages/free-guides"),("Leave a Review","/pages/real-talk-review")],
     [("Instagram","https://www.instagram.com/realtalkbookseries/"),
      # The vanity URL facebook.com/realtalkbookseries is dead. This page only
      # resolves by numeric profile id. Do not "tidy" this back to a name.
      ("Facebook","https://www.facebook.com/profile.php?id=61590076012812"),
      ("TikTok","https://www.tiktok.com/@realtalkbookseries")]),
    ("Ruby Doodle", [("Browse the Collection","https://payhip.com/IvoryRoadDigitalShop"),
                     ("Free Coloring Pages","/rd/"),("Leave a Review","/pages/ruby-doodle-review")], []),
    ("Ivory Road", [("About Us","/pages/about-us"),("Articles",BLOG + "/"),
                    ("Contact","/pages/contact"),("Privacy Policy","/pages/privacy-policy")],
     [("Instagram","https://www.instagram.com/ivoryroadshop"),
      ("Facebook","https://www.facebook.com/ivoryroadshop"),
      ("Pinterest","https://www.pinterest.com/ivoryroadshop/"),
      ("TikTok","https://www.tiktok.com/@ivoryroadshop"),
      ("YouTube","https://www.youtube.com/@ivoryroadshop")]),
]

SHELL = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<meta name="description" content="{desc}">
<meta name="p:domain_verify" content="7592345da59ea2f7ce6a536dd7e71500">
<link rel="canonical" href="{canonical}">
<meta property="og:type" content="{ogtype}">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{desc}">
<meta property="og:url" content="{canonical}">
{ogimage}<meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="/static/images/ivory-road-logo.png">
<link rel="preload" href="/static/fonts/inter-latin-var.woff2" as="font" type="font/woff2" crossorigin>
<link rel="preload" href="/static/fonts/lora-latin-var.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="/static/css/site.css">
<link rel="alternate" type="application/rss+xml" title="Real Talk Articles" href="/blogs/real-talk-articles/feed.xml">
<!-- Metricool web analytics (Ivory Road brand). Added Nov 14 2026. -->
<script>function loadScript(a){{var b=document.getElementsByTagName("head")[0],c=document.createElement("script");c.type="text/javascript",c.src="https://tracker.metricool.com/resources/be.js",c.onreadystatechange=a,c.onload=a,b.appendChild(c)}}loadScript(function(){{beTracker.t({{hash:"1f9faf14913029b299f96dfb57f4f9c5"}})}});</script>
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
{header}
<main id="main">
{body}
</main>
{footer}
<!-- Cloudflare Web Analytics. No cookies, no cross-site tracking, no personal data. -->
<script defer src='https://static.cloudflareinsights.com/beacon.min.js' data-cf-beacon='{{"token": "c3c701f8454b49b0bb1cb9bfb6cdb28a"}}'></script>
</body>
</html>
"""

def header_html():
    links = "".join(
        '<a href="{}">{}</a>'.format(u, html.escape(t)) for t, u in NAV
    )
    return ('<div class="announce">Get both free Real Talk guides for parents &amp; teen guys. '
            '<a href="/pages/free-guides">Download now</a></div>'
            '<header class="site-header"><div class="wrap">'
            '<a class="logo" href="/"><img src="/static/images/ivory-road-logo.png" '
            'alt="Ivory Road" width="150" height="58"></a>'
            '<nav class="nav" aria-label="Primary">{}</nav>'
            '</div></header>').format(links)

def footer_html():
    cols = []
    for name, links, socials in FOOTER:
        li = "".join('<li><a href="{}">{}</a></li>'.format(u, html.escape(t)) for t, u in links)
        soc = ""
        if socials:
            soc = '<div class="social">' + " ".join(
                '<a href="{}" rel="noopener">{}</a>'.format(u, html.escape(t)) for t, u in socials
            ) + "</div>"
        cols.append('<div><h4>{}</h4><ul>{}</ul>{}</div>'.format(html.escape(name), li, soc))
    return ('<footer class="site-footer"><div class="wrap">'
            '<div class="foot-cols">{}</div>'
            '<div class="foot-base"><span>We create things that matter.</span>'
            '<span>&copy; {} Ivory Road LLC. All rights reserved.</span></div>'
            '</div></footer>').format("".join(cols), datetime.now().year)

def subnav_html(current=""):
    links = "".join(
        '<a href="{}"{}>{}</a>'.format(
            u, ' aria-current="page"' if u.rstrip("/") == ("/" + current).rstrip("/") else "",
            html.escape(t))
        for t, u in SUBNAV
    )
    return ('<nav class="subnav" aria-label="Real Talk"><div class="wrap">{}</div></nav>'
            ).format(links)

def render(body, title, desc, canonical, ogtype="website", ogimage=None, subnav=None, published=None, schema=None):
    og = ''
    # Default share image for pages without their own. Only used once the file
    # exists, so no broken image tag is ever published.
    if not ogimage and (ROOT / DEFAULT_OGIMAGE.lstrip("/")).exists():
        ogimage = DEFAULT_OGIMAGE
    if ogimage:
        og = '<meta property="og:image" content="{}{}">\n'.format(SITE, ogimage)
    if published:
        og += ('<meta property="article:published_time" content="{}">\n'
               '<meta property="article:author" content="Dr. Scott Fuller">\n'
               '<meta name="author" content="Dr. Scott Fuller">\n').format(published)
    og += jsonld(schema)
    head = header_html()
    if subnav is not None:
        head += subnav_html(subnav)
    page = SHELL.format(title=html.escape(title), desc=html.escape(desc),
                        canonical=canonical, ogtype=ogtype, ogimage=og,
                        header=head, footer=footer_html(), body=body)
    return fix_images(page)

def write(path_parts, content):
    out = DIST.joinpath(*[p for p in path_parts if p]) / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(content, encoding="utf-8")
    return out

# ---------------------------------------------------------------- articles
MONTHS = ["January","February","March","April","May","June","July",
          "August","September","October","November","December"]

def pretty_date(iso):
    y, m, d = iso.split("-")
    return "{} {}, {}".format(MONTHS[int(m) - 1], int(d), y)

def load_articles():
    """Read articles-meta.tsv.

    status column: "live", "scheduled", or "draft".
      live       -> always published
      scheduled  -> published automatically once its published date has arrived
      draft      -> never published, whatever the date
    topic column is optional; falls back to ARTICLE_TOPICS then "Real Talk".
    """
    today = datetime.now().strftime("%Y-%m-%d")
    rows = []
    with open(EXPORT / "articles-meta.tsv", encoding="utf-8") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            body_file = EXPORT / "bodies" / (r["handle"] + ".html")
            if not body_file.exists():
                print("  !! missing body:", r["handle"]); continue
            raw = body_file.read_text(encoding="utf-8")
            raw = re.sub(r"<!--.*?-->", "", raw, flags=re.S).strip()
            ext = os.path.splitext(r["image_url"].split("?")[0])[1] or ".jpg"
            r["body"] = raw
            r["img"] = "/static/images/{}{}".format(r["handle"], ext)
            r["topic"] = ((r.get("topic") or "").strip()
                          or ARTICLE_TOPICS.get(r["handle"], "Real Talk"))
            if r["status"] == "scheduled" and r["published"] <= today:
                r["status"] = "live"
            rows.append(r)
    rows.sort(key=lambda x: x["published"], reverse=True)
    return rows

def build_articles(arts):
    live = [a for a in arts if a["status"] == "live"]
    for a in arts:
        if a["status"] != "live":
            continue          # scheduled posts stay unpublished until their date
        url = "{}/{}/".format(BLOG, a["handle"])
        body = """
<article class="section">
  <div class="article">
    <p class="breadcrumb"><a href="{blog}/">Real Talk Articles</a></p>
    <h1>{title}</h1>
    <p class="article__meta">{date} &middot; Dr. Scott Fuller</p>
  </div>
  <figure class="article__hero article"><img src="{img}" alt="{alt}" width="1200" height="675" loading="eager"></figure>
  <div class="article article__body">
{content}
  </div>
</article>
<section class="section s-sage section--edge">
  <div class="narrow center">
    <p class="eyebrow">Real Talk</p>
    <h2>Written for the teen boy who has more going on inside than he is letting on.</h2>
    <p>Four resources: a student book, a workbook, a parent guide, and a leader guide.</p>
    <div class="btns" style="justify-content:center">
      <a class="btn" href="/pages/real-talk">Explore the Series</a>
      <a class="btn btn--ghost" href="/pages/free-guides">Get a Free Guide</a>
    </div>
  </div>
</section>
""".format(blog=BLOG, title=html.escape(a["title"]), date=pretty_date(a["published"]),
           img=a["img"], alt=html.escape(a["alt"]), content=a["body"])
        # Optional columns: seo_title (<=60 chars, replaces "<title> | Ivory Road")
        # and meta_description (<=155 chars, says what the post is about).
        # Fall back to the old behavior when a row leaves them blank.
        desc = (a.get("meta_description") or "").strip() or summarize(a["body"])
        seo_title = (a.get("seo_title") or "").strip() or (a["title"] + " | Ivory Road")
        write([BLOG.strip("/"), a["handle"]],
              render(body, seo_title, desc,
                     SITE + url, ogtype="article", ogimage=a["img"],
                     subnav=BLOG.strip("/"), published=a["published"],
                     schema=article_schema(a, url, desc)))
    return live

def strip_tags(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", s)).strip()

def summarize(body, limit=155):
    """Meta description from the article's opening prose, not the title."""
    for para in re.findall(r"<p[^>]*>(.*?)</p>", body, flags=re.S):
        text = strip_tags(para)
        if len(text) < 40 or text.startswith(("This post was written", "Photo")):
            continue
        if len(text) <= limit:
            return text
        cut = text[:limit]
        stop = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
        if stop > 60:
            return cut[:stop + 1]
        return cut[:cut.rfind(" ")].rstrip(",;:") + "..."
    return strip_tags(body)[:limit]

def build_journal_index(live):
    cards = "".join("""
<a class="post-card" href="{blog}/{h}/" data-topic="{topic}" data-text="{search}">
  <img src="{img}" alt="{alt}" width="800" height="450" loading="lazy">
  <h3>{title}</h3>
  <p class="post-meta"><time datetime="{iso}">{date}</time> <span class="post-topic">{topic}</span></p>
</a>""".format(blog=BLOG, h=a["handle"], img=a["img"], alt=html.escape(a["alt"]),
               iso=a["published"], date=pretty_date(a["published"]),
               topic=html.escape(a["topic"]),
               search=html.escape((a["title"] + " " + a["topic"]).lower()),
               title=html.escape(a["title"])) for a in live)

    used = [t for t in TOPIC_ORDER
            if any(a["topic"] == t for a in live)]
    chips = '<button type="button" data-filter="all" aria-pressed="true">All</button>'
    chips += "".join('<button type="button" data-filter="{0}" aria-pressed="false">{0}</button>'.format(
        html.escape(t)) for t in used)

    body = """
<section class="section section--hero-tight">
  <div class="intro">
    <p class="eyebrow eyebrow--lg">Real Talk Articles</p>
    <h1>Honest writing for parents of teen boys.</h1>
    <p class="lede">Short, practical pieces on what teen guys are carrying, what it looks like from the outside, and how to stay close while they figure it out.</p>
    <div class="topics">{chips}</div>
    <label class="skip" for="article-search">Search articles</label>
    <input id="article-search" class="topic-search" type="search" placeholder="Search anger, friends, confidence, faith..." autocomplete="off">
  </div>
</section>
<section class="section--tight section--pull">
  <div class="wrap">
    <div class="posts" id="post-grid">{cards}</div>
    <p class="posts-empty" id="posts-empty" hidden>Nothing matches that yet. Try another topic or a different word.</p>
  </div>
</section>

<script>
(function(){{
  var grid = document.getElementById('post-grid');
  if(!grid) return;
  var cards = [].slice.call(grid.querySelectorAll('.post-card'));
  var chips = [].slice.call(document.querySelectorAll('.topics button'));
  var box = document.getElementById('article-search');
  var empty = document.getElementById('posts-empty');
  var topic = 'all';

  function apply(){{
    var q = (box.value || '').trim().toLowerCase();
    var shown = 0;
    cards.forEach(function(c){{
      var okTopic = topic === 'all' || c.dataset.topic === topic;
      var okText = !q || c.dataset.text.indexOf(q) > -1;
      var show = okTopic && okText;
      c.hidden = !show;
      if(show) shown++;
    }});
    empty.hidden = shown > 0;
  }}

  chips.forEach(function(b){{
    b.addEventListener('click', function(){{
      topic = b.dataset.filter;
      chips.forEach(function(x){{ x.setAttribute('aria-pressed', x === b ? 'true' : 'false'); }});
      apply();
    }});
  }});
  box.addEventListener('input', apply);
  apply();
}})();
</script>
""".format(cards=cards, chips=chips)
    write([BLOG.strip("/")], render(body, "Real Talk Articles | Ivory Road",
          "Honest writing for parents of teen boys on identity, emotions, and real-life faith. What he feels but won't say, and how to meet him there.",
          SITE + BLOG + "/", subnav=BLOG.strip("/")))

def build_feed(live):
    items = []
    for a in live[:30]:
        url = "{}{}/{}/".format(SITE, BLOG, a["handle"])
        items.append("""  <item>
    <title>{t}</title>
    <link>{u}</link>
    <guid isPermaLink="true">{u}</guid>
    <pubDate>{d}</pubDate>
    <description>{t}</description>
  </item>""".format(t=html.escape(a["title"]), u=url,
                    d=datetime.strptime(a["published"], "%Y-%m-%d").strftime("%a, %d %b %Y 14:00:00 +0000")))
    feed = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
  <title>Real Talk Articles</title>
  <link>{site}{blog}/</link>
  <description>Honest writing for parents of teen boys.</description>
  <language>en-us</language>
{items}
</channel></rss>
""".format(site=SITE, blog=BLOG, items="\n".join(items))
    p = DIST / BLOG.strip("/") / "feed.xml"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(feed, encoding="utf-8")

def build_sitemap(urls):
    body = "".join("  <url><loc>{}{}</loc></url>\n".format(SITE, u) for u in urls)
    (DIST / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + body + "</urlset>\n",
        encoding="utf-8")
    (DIST / "robots.txt").write_text(
        "User-agent: *\nAllow: /\n\nSitemap: {}/sitemap.xml\n".format(SITE), encoding="utf-8")

# ---------------------------------------------------------------- main
# ---------------------------------------------------------------- link cleanup
# Rewrites internal links in the built HTML so they point straight at the
# canonical address: www host, https, trailing slash. Without this, each
# slashless link costs a 308 hop and each apex link a 301 hop.
_HREF = re.compile(r'href="([^"]*)"')

def _canon_href(url):
    for apex in ("https://ivoryroad.shop", "http://ivoryroad.shop", "http://www.ivoryroad.shop"):
        if url == apex or url.startswith(apex + "/") or url.startswith(apex + "?") or url.startswith(apex + "#"):
            url = SITE + url[len(apex):]
            break
    if url == SITE:
        return SITE + "/"
    if url.startswith(SITE):
        prefix, rest = SITE, url[len(SITE):]
    elif url.startswith("/") and not url.startswith("//"):
        prefix, rest = "", url
    else:
        return url
    cut = len(rest)
    for ch in "?#":
        i = rest.find(ch)
        if i != -1:
            cut = min(cut, i)
    path, tail = rest[:cut], rest[cut:]
    if path and not path.endswith("/") and "." not in path.rsplit("/", 1)[-1]:
        if (DIST / path.lstrip("/") / "index.html").exists():
            path += "/"
    return prefix + path + tail

def normalize_links():
    changed = 0
    for f in DIST.rglob("*.html"):
        s = f.read_text(encoding="utf-8")
        t = _HREF.sub(lambda m: 'href="{}"'.format(_canon_href(m.group(1))), s)
        if t != s:
            f.write_text(t, encoding="utf-8")
            changed += 1
    print("Normalized links in {} files".format(changed))

def main():
    # Rebuild in place. Files are overwritten, not deleted first, because some
    # synced/managed folders disallow unlink. If you rename or remove a page,
    # delete dist/ by hand once and rebuild.
    try:
        if DIST.exists():
            shutil.rmtree(DIST)
    except (PermissionError, OSError):
        print("  note: could not clear dist/, overwriting in place")
    DIST.mkdir(parents=True, exist_ok=True)

    # static assets
    shutil.copytree(STATIC, DIST / "static", dirs_exist_ok=True)
    imgs = DIST / "static" / "images"
    imgs.mkdir(parents=True, exist_ok=True)
    for f in (EXPORT / "images").iterdir():
        if f.is_file():
            shutil.copy2(f, imgs / f.name)

    urls = []

    # static pages
    for path, frag, title, desc in PAGES:
        src = CONTENT / frag
        if not src.exists():
            print("  !! missing fragment:", frag); continue
        page_schema = None
        if path == "":
            page_schema = home_schema()
        elif path == "pages/real-talk":
            page_schema = books_schema()
        write(path.split("/") if path else [], render(src.read_text(encoding="utf-8"),
              title, desc, SITE + ("/" + path + "/" if path else "/"),
              subnav=path if path in SUBNAV_PAGES else None,
              ogimage="/static/images/share-ruby-doodle.jpg" if path.startswith("pages/ruby-doodle") else None,
              schema=page_schema))
        urls.append("/" + path + "/" if path else "/")

    # funnel (standalone, not added to urls so it stays out of the sitemap)
    build_funnel()
    build_rd_funnel()
    build_rd_books()

    # articles
    arts = load_articles()
    live = build_articles(arts)
    build_journal_index(live)
    build_feed(live)
    urls.append(BLOG + "/")
    urls += ["{}/{}/".format(BLOG, a["handle"]) for a in live]

    build_sitemap(urls)

    # Cloudflare Pages redirects (old paths that are NOT being mirrored)
    (DIST / "404.html").write_text(render(
        "<h1>That page is not here</h1>"
        "<p>The link may be old, or the address may have a typo.</p>"
        "<ul>"
        "<li><a href=\"/pages/real-talk/\">Real Talk for teen guys</a></li>"
        "<li><a href=\"/blogs/real-talk-articles/\">Articles for parents</a></li>"
        "<li><a href=\"/pages/free-guides/\">Free downloads</a></li>"
        "<li><a href=\"/pages/ruby-doodle/\">Ruby Doodle coloring books</a></li>"
        "</ul>",
        "Page not found | Ivory Road",
        "That page is not here. Here is where to go instead.",
        SITE + "/"), encoding="utf-8")

    (DIST / "_redirects").write_text(
        # Hearts and Home welcome sequence, Email 1. Points at the hosted PDF
        # rather than the file directly so the filename can change later
        # without breaking email that has already gone out.
        "/guide                       /static/files/real-talk-hearts-and-home.pdf  301\n"
        # Real Talk Tools, the teen guide. Same pattern as /guide: a stable short
        # path so the filename can change without breaking email already sent.
        "/tools                       /static/files/real-talk-tools.pdf            301\n"
        # Ruby Doodle free coloring pages, delivered from /rd/thanks/. Same
        # stable short path pattern as /guide and /tools.
        "/coloring                    /static/files/ruby-doodle-free-coloring-pages.pdf  301\n"
        "/pages/start-here            /pages/real-talk/        301\n"
        "/pages/real-talk-resources   /pages/free-guides/      301\n"
        "/pages/real-talk-starter-pack /pages/free-guides/     301\n"
        "/pages/free-resource-library /pages/free-guides/      301\n"
        "/pages/shop-all              /pages/real-talk/        301\n"
        "/pages/blog                  /blogs/real-talk-articles/  301\n"
        "/collections/books           /pages/real-talk/        301\n"
        "/collections/coloring-books  /pages/ruby-doodle/      301\n"
        "/collections                 /pages/real-talk/        301\n"
        "/cart                        /                        301\n"
        "/policies/refund-policy      /pages/contact/          301\n"
        "/policies/shipping-policy    /pages/contact/          301\n"
        "/policies/privacy-policy     /pages/privacy-policy/   301\n"
        "/collections/*               /pages/real-talk/        301\n"
        "/products/free-coloring-pages-by-ruby-doodle  /rd/  301\n"
        "/products/the-pickup-truck-a-vintage-collection-of-classic-pickups-digital-pages https://payhip.com/b/E1Bgy 301\n"
        "/products/classic-cars-around-the-world-a-coloring-book-for-classic-car-enthusiasts-digital-pages https://payhip.com/b/7OLIQ 301\n"
        "/products/cozy-country-charm-coloring-book-simple-and-serene-escape-to-peaceful-settings-digital-pages https://payhip.com/b/NM0BG 301\n"
        "/products/winter-fun-a-fun-coloring-and-amazing-activity-book-digital-pages https://payhip.com/b/NbhBd 301\n"
        "/products/tale-of-two-a-celebration-of-unique-friendships-coloring-book-digital-pages https://payhip.com/b/REnX9 301\n"
        "/products/toddlers-animal-coloring-book-fun-and-educational-bilingual-english-spanish-digital-pages-copy https://payhip.com/b/YVZJH 301\n"
        "/products/digital-bundle-the-master-collection-coloring-pages https://payhip.com/b/ME1vx 301\n"
        "/products/real-talk-hearts-and-home  /pages/hearts-and-home/  301\n"
        "/products/real-talk-tools-free-starter-pack-for-teen-guys-pdf  /pages/real-talk-tools/  301\n"
        "/products/real-talk          /pages/real-talk/       301\n"
        "/products/real-talk-*        /pages/real-talk/       301\n"
        "/products/*                  /pages/ruby-doodle/      301\n"
        "/pages/dr-scott-fuller       /pages/about-us/         301\n"
        "/pages/data-sharing-opt-out  /pages/privacy-policy/   301\n"
        "/pages/privacy               /pages/privacy-policy/   301\n"
        "/pages/how-to-use-real-talk-series  /pages/real-talk/ 301\n"
        "/pages/real-talk-links       /pages/real-talk/        301\n"
        "/pages/20-free-coloring-pages-by-ruby-doodle  /rd/  301\n"
        "/blogs/walk-talk-down-ivory-road  /blogs/real-talk-articles/  301\n"
        "/blogs/walk-talk-down-ivory-road/*  /blogs/real-talk-articles/  301\n"
        "/pages/faq                   /pages/real-talk/        301\n"
        "/pages/floral                /                       301\n"
        "/pages/lifestyle             /                       301\n"
        "/pages/studio-work           /                       301\n"
        "/pages/inspiration           /                       301\n"
        "/pages/for-youth-pastors /pages/for-leaders/ 301\n"
        "/blogs/real-talk-articles/when-teen-son-feels-alone  /blogs/real-talk-articles/teen-boy-loneliness-what-god-sees  301\n",
        encoding="utf-8")

    normalize_links()

    n_html = sum(1 for _ in DIST.rglob("index.html"))
    print("Built {} pages ({} live articles) into {}".format(n_html, len(live), DIST))
    queued = [(a["published"], a["handle"]) for a in arts if a["status"] == "scheduled"]
    for d, h in sorted(queued):
        print("  queued for {}: {}".format(d, h))
    drafts = [a["handle"] for a in arts if a["status"] == "draft"]
    if drafts:
        print("  drafts (never published): " + ", ".join(drafts))

if __name__ == "__main__":
    main()
