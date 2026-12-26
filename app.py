import os
import sqlite3
from datetime import datetime
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, session, flash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "cancha_py_clave_secreta_2026")
DB = os.environ.get("DB_PATH", "canchapy.db")


def get_db():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    c = conn.cursor()

    c.execute("""
    CREATE TABLE IF NOT EXISTS usuarios (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        rol TEXT NOT NULL,
        nombre_completo TEXT NOT NULL,
        ci TEXT NOT NULL,
        celular TEXT NOT NULL,
        email TEXT UNIQUE NOT NULL,
        password TEXT NOT NULL
    )
    """)

    c.execute("""
    CREATE TABLE IF NOT EXISTS canchas (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        dueno_id INTEGER NOT NULL,
        nombre TEXT NOT NULL,
        direccion TEXT DEFAULT 'Paraguay',
        lat REAL DEFAULT -25.5163,
        lng REAL DEFAULT -54.6114,
        precio INTEGER DEFAULT 120000,
        promocion TEXT DEFAULT '',
        activa INTEGER DEFAULT 1,
        FOREIGN KEY (dueno_id) REFERENCES usuarios(id)
    )
    """)

    c.execute("""
    CREATE TABLE IF NOT EXISTS reservas (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        cancha_id INTEGER NOT NULL,
        fecha TEXT NOT NULL,
        hora TEXT NOT NULL,
        tipo TEXT NOT NULL,
        usuario_id INTEGER,
        cantidad_horas INTEGER DEFAULT 1,
        FOREIGN KEY (cancha_id) REFERENCES canchas(id),
        FOREIGN KEY (usuario_id) REFERENCES usuarios(id)
    )
    """)

    c.execute("SELECT id FROM usuarios WHERE email = ?", ("admin@canchapy.com",))
    if not c.fetchone():
        c.execute("""
            INSERT INTO usuarios (rol, nombre_completo, ci, celular, email, password)
            VALUES ('admin', 'Administrador Cancha Py', '0000000', '0981000000', 'admin@canchapy.com', 'admin123')
        """)

    conn.commit()
    conn.close()


def login_required(rol=None):
    def decorator(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            if "user_id" not in session:
                return redirect(url_for("login"))
            if rol and session.get("rol") != rol:
                flash("No tienes permiso para ver esta página.")
                return redirect(url_for("index"))
            return f(*args, **kwargs)
        return wrapper
    return decorator


@app.route("/")
def index():
    conn = get_db()
    canchas = conn.execute("SELECT * FROM canchas WHERE activa = 1").fetchall()
    conn.close()
    return render_template("index.html", canchas=[dict(c) for c in canchas])


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form["email"]
        password = request.form["password"]
        conn = get_db()
        user = conn.execute(
            "SELECT * FROM usuarios WHERE email = ? AND password = ? AND rol != 'admin'",
            (email, password)
        ).fetchone()
        conn.close()
        if user:
            session["user_id"] = user["id"]
            session["nombre"] = user["nombre_completo"]
            session["rol"] = user["rol"]
            if user["rol"] == "dueno":
                return redirect(url_for("panel_dueno"))
            return redirect(url_for("index"))
        flash("Correo o contraseña incorrectos.")
    return render_template("login.html")


@app.route("/admin-login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        email = request.form["email"]
        password = request.form["password"]
        conn = get_db()
        user = conn.execute(
            "SELECT * FROM usuarios WHERE email = ? AND password = ? AND rol = 'admin'",
            (email, password)
        ).fetchone()
        conn.close()
        if user:
            session["user_id"] = user["id"]
            session["nombre"] = user["nombre_completo"]
            session["rol"] = user["rol"]
            return redirect(url_for("panel_admin"))
        flash("Acceso administrativo no válido.")
    return render_template("admin_login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/registro/<tipo>", methods=["GET", "POST"])
def registro(tipo):
    if tipo not in ("dueno", "futbolista"):
        return redirect(url_for("index"))

    if request.method == "POST":
        nombre = request.form["nombre_completo"]
        ci = request.form["ci"]
        celular = request.form["celular"]
        email = request.form["email"]
        password = request.form["password"]

        conn = get_db()
        try:
            cur = conn.cursor()
            cur.execute("""
                INSERT INTO usuarios (rol, nombre_completo, ci, celular, email, password)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (tipo, nombre, ci, celular, email, password))
            user_id = cur.lastrowid

            if tipo == "dueno":
                nombre_cancha = request.form["nombre_cancha"]
                cur.execute("""
                    INSERT INTO canchas (dueno_id, nombre)
                    VALUES (?, ?)
                """, (user_id, nombre_cancha))

            conn.commit()
            flash("¡Cuenta creada con éxito! Ya puedes iniciar sesión.")
            return redirect(url_for("login"))
        except sqlite3.IntegrityError:
            flash("Ese correo ya está registrado.")
        finally:
            conn.close()

    return render_template("registro.html", tipo=tipo)


@app.route("/cancha/<int:cancha_id>")
def ver_cancha(cancha_id):
    fecha = request.args.get("fecha", datetime.now().strftime("%Y-%m-%d"))
    horas = [f"{h:02d}:00" for h in range(8, 24)]

    conn = get_db()
    cancha = conn.execute("SELECT * FROM canchas WHERE id = ? AND activa = 1", (cancha_id,)).fetchone()
    if not cancha:
        conn.close()
        flash("Cancha no disponible.")
        return redirect(url_for("index"))

    reservas = conn.execute(
        "SELECT * FROM reservas WHERE cancha_id = ? AND fecha = ?",
        (cancha_id, fecha)
    ).fetchall()
    conn.close()

    estado_horas = {}
    for h in horas:
        de_hora = [r for r in reservas if r["hora"] == h]
        desafio = any(r["tipo"] in ("desafio", "bloqueado_dueno") for r in de_hora)
        juntes = [r for r in de_hora if r["tipo"] == "junte"]
        estado_horas[h] = {
            "ocupado": desafio,
            "junte_count": len(juntes),
            "ya_anotado": any(r["usuario_id"] == session.get("user_id") for r in juntes)
        }

    return render_template("cancha.html", cancha=cancha, fecha=fecha, horas=horas, estado=estado_horas)


@app.route("/reservar/<int:cancha_id>", methods=["POST"])
@login_required("futbolista")
def reservar(cancha_id):
    fecha = request.form["fecha"]
    hora = request.form["hora"]
    tipo = request.form["tipo"]
    horas_duracion = int(request.form.get("cantidad_horas", 1))

    conn = get_db()
    if tipo == "desafio":
        h_inicio = int(hora.split(":")[0])
        for i in range(horas_duracion):
            h_str = f"{h_inicio + i:02d}:00"
            conn.execute("""
                INSERT INTO reservas (cancha_id, fecha, hora, tipo, usuario_id, cantidad_horas)
                VALUES (?, ?, ?, 'desafio', ?, ?)
            """, (cancha_id, fecha, h_str, session["user_id"], horas_duracion))
        flash(f"¡Desafío reservado para el {fecha} a las {hora}!")
    elif tipo == "junte":
        conn.execute("""
            INSERT INTO reservas (cancha_id, fecha, hora, tipo, usuario_id)
            VALUES (?, ?, ?, 'junte', ?)
        """, (cancha_id, fecha, hora, session["user_id"]))
        flash(f"¡Te sumaste al Junte del {fecha} a las {hora}!")

    conn.commit()
    conn.close()
    return redirect(url_for("ver_cancha", cancha_id=cancha_id, fecha=fecha))


@app.route("/dueno", methods=["GET", "POST"])
@login_required("dueno")
def panel_dueno():
    fecha = request.args.get("fecha", datetime.now().strftime("%Y-%m-%d"))
    cancha_id_param = request.args.get("cancha_id", type=int)

    conn = get_db()
    canchas = conn.execute(
        "SELECT * FROM canchas WHERE dueno_id = ? ORDER BY id ASC",
        (session["user_id"],)
    ).fetchall()

    if not canchas:
        conn.close()
        flash("Aún no tienes canchas registradas.")
        return redirect(url_for("index"))

    cancha = next((c for c in canchas if c["id"] == cancha_id_param), canchas[0])

    if request.method == "POST":
        accion = request.form.get("accion", "editar")

        if accion == "agregar":
            nombre_nueva = request.form["nombre_nueva"].strip()
            precio_nuevo = int(request.form.get("precio_nuevo") or cancha["precio"])
            promo_nueva = request.form.get("promocion_nueva", "").strip()
            copiar_ubicacion = request.form.get("copiar_ubicacion") == "1"

            direccion = cancha["direccion"] if copiar_ubicacion else request.form.get("direccion_nueva", cancha["direccion"])
            lat = cancha["lat"] if copiar_ubicacion else float(request.form.get("lat_nueva") or cancha["lat"])
            lng = cancha["lng"] if copiar_ubicacion else float(request.form.get("lng_nueva") or cancha["lng"])

            cur = conn.cursor()
            cur.execute("""
                INSERT INTO canchas (dueno_id, nombre, direccion, lat, lng, precio, promocion, activa)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1)
            """, (session["user_id"], nombre_nueva, direccion, lat, lng, precio_nuevo, promo_nueva))
            nueva_id = cur.lastrowid
            conn.commit()
            conn.close()
            flash(f"Se agregó '{nombre_nueva}' al mismo local.")
            return redirect(url_for("panel_dueno", cancha_id=nueva_id, fecha=fecha))

        cancha_edit_id = int(request.form.get("cancha_id", cancha["id"]))
        propia = conn.execute(
            "SELECT id FROM canchas WHERE id = ? AND dueno_id = ?",
            (cancha_edit_id, session["user_id"])
        ).fetchone()
        if propia:
            nombre = request.form["nombre"]
            direccion = request.form["direccion"]
            lat = float(request.form["lat"])
            lng = float(request.form["lng"])
            precio = int(request.form["precio"])
            promocion = request.form["promocion"]

            conn.execute("""
                UPDATE canchas SET nombre=?, direccion=?, lat=?, lng=?, precio=?, promocion=?
                WHERE id=? AND dueno_id=?
            """, (nombre, direccion, lat, lng, precio, promocion, cancha_edit_id, session["user_id"]))
            conn.commit()
            flash("Datos de la cancha actualizados.")
        conn.close()
        return redirect(url_for("panel_dueno", cancha_id=cancha_edit_id, fecha=fecha))

    reservas = conn.execute("""
        SELECT r.*, u.nombre_completo FROM reservas r
        LEFT JOIN usuarios u ON r.usuario_id = u.id
        WHERE r.cancha_id = ? AND r.fecha = ?
        ORDER BY r.hora
    """, (cancha["id"], fecha)).fetchall()
    conn.close()

    return render_template(
        "dueno.html",
        canchas=canchas,
        cancha=cancha,
        reservas=reservas,
        fecha=fecha
    )


@app.route("/dueno/bloquear_hora", methods=["POST"])
@login_required("dueno")
def bloquear_hora():
    cancha_id = int(request.form["cancha_id"])
    fecha = request.form["fecha"]
    hora = request.form["hora"]

    conn = get_db()
    cancha = conn.execute(
        "SELECT id FROM canchas WHERE id = ? AND dueno_id = ?",
        (cancha_id, session["user_id"])
    ).fetchone()
    if cancha:
        conn.execute("""
            INSERT INTO reservas (cancha_id, fecha, hora, tipo, usuario_id)
            VALUES (?, ?, ?, 'bloqueado_dueno', ?)
        """, (cancha["id"], fecha, hora, session["user_id"]))
        conn.commit()
        flash(f"Horario {hora} marcado como reservado.")
    conn.close()
    return redirect(url_for("panel_dueno", cancha_id=cancha_id, fecha=fecha))


@app.route("/admin")
@login_required("admin")
def panel_admin():
    conn = get_db()
    duenos = conn.execute("""
        SELECT c.id as cancha_id, c.nombre as cancha_nombre, c.direccion, c.activa,
               u.nombre_completo, u.ci, u.celular, u.email
        FROM canchas c
        JOIN usuarios u ON c.dueno_id = u.id
        ORDER BY u.nombre_completo, c.id
    """).fetchall()
    conn.close()
    return render_template("admin.html", duenos=duenos)


@app.route("/admin/toggle_cancha/<int:cancha_id>", methods=["POST"])
@login_required("admin")
def toggle_cancha(cancha_id):
    conn = get_db()
    cancha = conn.execute("SELECT activa FROM canchas WHERE id = ?", (cancha_id,)).fetchone()
    nuevo_estado = 0 if cancha["activa"] == 1 else 1
    conn.execute("UPDATE canchas SET activa = ? WHERE id = ?", (nuevo_estado, cancha_id))
    conn.commit()
    conn.close()
    flash("Estado de la cancha actualizado.")
    return redirect(url_for("panel_admin"))


init_db()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=True)