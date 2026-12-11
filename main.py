"""Boss Adriano - suivi statistique des matchs virtuels FIFA (1xBet).

Le bot enregistre les resultats, calcule des frequences et affiche les
tendances des derniers matchs. Ce sont des statistiques historiques,
pas des predictions : le tirage des virtuels est fait par le serveur.
"""
import os, json, time, logging, threading, http.server, socketserver
import requests

TOKEN = os.environ.get("BOT_TOKEN", "").strip()
OWNER_ID = os.environ.get("OWNER_ID", "").strip()
PORT = int(os.environ.get("PORT", "10000"))
DATA_FILE = os.environ.get("DATA_FILE", "/tmp/boss_adriano.json")
API = "https://api.telegram.org/bot" + TOKEN

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

L = threading.Lock()

def load():
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"results": []}

def save(d):
    try:
        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump(d, f)
    except Exception as e:
        logging.warning("sauvegarde impossible: %s", e)

def tg(method, **params):
    try:
        r = requests.post(API + "/" + method, json=params, timeout=25)
        if r.status_code != 200:
            logging.warning("Telegram %s HTTP %s: %s", method, r.status_code, r.text[:200])
        return r.json()
    except Exception as e:
        logging.warning("Telegram %s erreur: %s", method, e)
        return {}

def send(chat_id, text):
    tg("sendMessage", chat_id=chat_id, text=text, disable_web_page_preview=True)

def parse_score(text):
    """Accepte 2-1, 2:1, 2 1."""
    raw = text.replace(":", "-").replace(" ", "-")
    parts = [p for p in raw.split("-") if p != ""]
    if len(parts) != 2:
        return None
    try:
        a, b = int(parts[0]), int(parts[1])
    except ValueError:
        return None
    if a < 0 or b < 0 or a > 20 or b > 20:
        return None
    return a, b

def pct(n, total):
    if total <= 0:
        return 0
    return round(100.0 * n / total)

def analyse(results, window):
    rows = results[-window:]
    n = len(rows)
    if n == 0:
        return None
    h = sum(1 for r in rows if r[0] > r[1])
    d = sum(1 for r in rows if r[0] == r[1])
    a = sum(1 for r in rows if r[0] < r[1])
    goals = sum(r[0] + r[1] for r in rows)
    over15 = sum(1 for r in rows if r[0] + r[1] > 1)
    over25 = sum(1 for r in rows if r[0] + r[1] > 2)
    btts = sum(1 for r in rows if r[0] > 0 and r[1] > 0)
    scores = {}
    for r in rows:
        k = "%d-%d" % (r[0], r[1])
        scores[k] = scores.get(k, 0) + 1
    top = sorted(scores.items(), key=lambda x: (-x[1], x[0]))[:3]
    # series en cours
    def streak(pred):
        count = 0
        for r in reversed(rows):
            if pred(r):
                count += 1
            else:
                break
        return count
    return {
        "n": n,
        "home": pct(h, n), "draw": pct(d, n), "away": pct(a, n),
        "avg_goals": round(goals / float(n), 2),
        "over15": pct(over15, n), "over25": pct(over25, n), "btts": pct(btts, n),
        "top_scores": top,
        "streak_home": streak(lambda r: r[0] > r[1]),
        "streak_draw": streak(lambda r: r[0] == r[1]),
        "streak_away": streak(lambda r: r[0] < r[1]),
        "streak_over25": streak(lambda r: r[0] + r[1] > 2),
        "streak_under25": streak(lambda r: r[0] + r[1] <= 2),
    }

def block(st, label):
    lines = ["%s sur les %d derniers matchs" % (label, st["n"])]
    lines.append("1 (domicile) : %d%%   X (nul) : %d%%   2 (exterieur) : %d%%" % (st["home"], st["draw"], st["away"]))
    lines.append("Buts par match : %s" % st["avg_goals"])
    lines.append("Plus de 1,5 but : %d%%   Plus de 2,5 but : %d%%" % (st["over15"], st["over25"]))
    lines.append("Les deux marquent : %d%%" % st["btts"])
    if st["top_scores"]:
        lines.append("Scores les plus frequents : " + ", ".join("%s (%d fois)" % (s, c) for s, c in st["top_scores"]))
    return "\n".join(lines)

def tendance(results, window):
    st = analyse(results, window)
    if not st:
        return None
    options = [
        ("1", st["home"]), ("X", st["draw"]), ("2", st["away"]),
    ]
    best = max(options, key=lambda x: x[1])
    goals = [("Plus de 1,5 but", st["over15"]), ("Moins de 1,5 but", 100 - st["over15"]),
             ("Plus de 2,5 but", st["over25"]), ("Moins de 2,5 but", 100 - st["over25"])]
    best_goals = max(goals, key=lambda x: x[1])
    return st, best, best_goals

HELP = (
    "Boss Adriano, statistiques des virtuels FIFA.\n\n"
    "/resultat 2-1 : enregistre le dernier match termine\n"
    "/serie 2-1 0-0 1-2 : enregistre plusieurs resultats d'un coup\n"
    "Tu peux aussi coller directement une suite de scores : 2-1 0-0 1-2\n"
    "/stats : tendances sur les 30 derniers matchs\n"
    "/stats 15 : tendances sur les 15 derniers\n"
    "/prochain : lecture statistique pour le prochain match\n"
    "/avis : ce que le bot aurait joue, avec la fiabilite\n"
    "/annuler : retire le dernier resultat enregistre\n"
    "/aide : ce message\n\n"
    "Ce sont des frequences historiques, pas des predictions : le resultat "
    "des virtuels est tire par le serveur de 1xBet."
)

def handle(msg):
    chat_id = msg.get("chat", {}).get("id")
    text = (msg.get("text") or "").strip()
    if not chat_id or not text:
        return
    low = text.lower()

    if low.startswith("/start"):
        send(chat_id, "Boss Adriano est pret.\n\n" + HELP)
        return
    if low.startswith("/aide") or low.startswith("/help"):
        send(chat_id, HELP)
        return
    if low.startswith("/resultat"):
        rest = text[len("/resultat"):].strip()
        score = parse_score(rest)
        if not score:
            send(chat_id, "Envoie le score sous la forme /resultat 2-1 (buts de l'equipe a domicile puis de l'exterieur).")
            return
        with L:
            d = load()
            d["results"].append([score[0], score[1], int(time.time())])
            d["results"] = d["results"][-500:]
            save(d)
            total = len(d["results"])
        send(chat_id, "Enregistre : %d-%d. Total : %d matchs." % (score[0], score[1], total))
        return
    if low.startswith("/serie"):
        rest = text[len("/serie"):].strip()
        added, refused = [], 0
        with L:
            d = load()
            for token in rest.replace(",", " ").split():
                score = parse_score(token)
                if score:
                    d["results"].append([score[0], score[1], int(time.time())])
                    added.append("%d-%d" % score)
                else:
                    refused += 1
            d["results"] = d["results"][-500:]
            save(d)
            total = len(d["results"])
        if not added:
            send(chat_id, "Aucun score valide. Exemple : /serie 2-1 0-0 1-2")
            return
        msg_out = "%d resultats ajoutes : %s." % (len(added), ", ".join(added))
        if refused:
            msg_out += " %d ignore(s)." % refused
        msg_out += " Total : %d matchs." % total
        send(chat_id, msg_out)
        return
    if low.startswith("/annuler"):
        with L:
            d = load()
            if not d["results"]:
                send(chat_id, "Aucun resultat enregistre.")
                return
            last = d["results"].pop()
            save(d)
            total = len(d["results"])
        send(chat_id, "Retire : %d-%d. Total : %d matchs." % (last[0], last[1], total))
        return
    if low.startswith("/avis"):
        window = 30
        parts = text.split()
        if len(parts) > 1 and parts[1].isdigit():
            window = max(5, min(200, int(parts[1])))
        with L:
            d = load()
        if not d["results"]:
            send(chat_id, "Aucun resultat pour l'instant. Enregistre un score : /resultat 2-1")
            return
        got = tendance(d["results"], window)
        if not got:
            send(chat_id, "Pas assez de resultats.")
            return
        st, best, best_goals = got
        issues = []
        issues.append("Ce que j'aurais joue : %s" % best[0])
        issues.append("Tendance buts : %s" % best_goals[0])
        if st["top_scores"]:
            issues.append("Score le plus frequent : %s" % st["top_scores"][0][0])
        lines = [block(st, "Base statistique"), ""]
        lines.append("\n".join(issues))
        lines.append("")
        lines.append("Fiabilite : %d%% de cas favorables sur les %d derniers matchs." % (best[1], st["n"]))
        lines.append("Ce n'est pas sur : chaque match virtuel reste un tirage independant, ces chiffres ne font que decrire le passe.")
        send(chat_id, "\n".join(lines))
        return
    if low.startswith("/stats") or low.startswith("/prochain"):
        window = 30
        parts = text.split()
        if len(parts) > 1 and parts[1].isdigit():
            window = max(5, min(200, int(parts[1])))
        with L:
            d = load()
        if not d["results"]:
            send(chat_id, "Aucun resultat pour l'instant. Enregistre un score : /resultat 2-1")
            return
        if low.startswith("/stats"):
            st = analyse(d["results"], window)
            send(chat_id, block(st, "Tendances"))
            return
        got = tendance(d["results"], window)
        if not got:
            send(chat_id, "Pas assez de resultats.")
            return
        st, best, best_goals = got
        lines = [block(st, "Base statistique"), ""]
        lines.append("Lecture majoritaire : %s (%d%% des cas)" % (best[0], best[1]))
        lines.append("Tendance buts : %s (%d%%)" % (best_goals[0], best_goals[1]))
        lines.append("Series en cours : 1 -> %d, X -> %d, 2 -> %d, +2,5 -> %d, -2,5 -> %d" % (
            st["streak_home"], st["streak_draw"], st["streak_away"], st["streak_over25"], st["streak_under25"]))
        lines.append("")
        lines.append("Frequences historiques, pas une garantie : chaque match virtuel reste un tirage independant.")
        send(chat_id, "\n".join(lines))
        return

    tokens = text.replace(",", " ").split()
    if len(tokens) >= 2 and all(parse_score(t) for t in tokens):
        added = []
        with L:
            d = load()
            for t in tokens:
                sc = parse_score(t)
                d["results"].append([sc[0], sc[1], int(time.time())])
                added.append("%d-%d" % sc)
            d["results"] = d["results"][-500:]
            save(d)
            total = len(d["results"])
        send(chat_id, "%d scores enregistres : %s. Total : %d matchs." % (len(added), ", ".join(added), total))
        return
    send(chat_id, "Commande inconnue.\n\n" + HELP)

def poll():
    offset = 0
    while True:
        try:
            r = requests.get(API + "/getUpdates", params={"offset": offset, "timeout": 30}, timeout=45)
            data = r.json()
            for upd in data.get("result", []):
                offset = upd["update_id"] + 1
                msg = upd.get("message") or upd.get("edited_message")
                if msg:
                    threading.Thread(target=handle, args=(msg,), daemon=True).start()
        except Exception as e:
            logging.warning("poll: %s", e)
            time.sleep(3)

class Health(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"ok"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *a):
        pass

def serve():
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer(("", PORT), Health) as httpd:
        httpd.serve_forever()

def main():
    if not TOKEN:
        logging.error("BOT_TOKEN manquant")
        return
    logging.info("Boss Adriano demarre")
    threading.Thread(target=serve, daemon=True).start()
    me = tg("getMe")
    if me.get("ok"):
        logging.info("Bot: %s", me["result"].get("username"))
    else:
        logging.warning("getMe a echoue, verifie le jeton")
    poll()

if __name__ == "__main__":
    main()
