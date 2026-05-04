from flask import Flask, request, send_file, render_template
import uuid
from GraphicAppAl import process_image
import os

app = Flask(__name__)

UPLOAD_FOLDER = "tmp"
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/process", methods=["POST"])
def process():
    file = request.files["image"]

    base_radius = float(request.form.get("base_radius", 5))
    min_radius = float(request.form.get("min_radius", 4))

    base_radius = max(1, min(base_radius, 50))
    min_radius = max(0, min(min_radius, 20))

    input_path = os.path.join(UPLOAD_FOLDER, f"{uuid.uuid4()}.png")
    output_path = os.path.join(UPLOAD_FOLDER, f"{uuid.uuid4()}_out.png")

    file.save(input_path)

    process_image(
        input_path,
        output_path,
        base_radius=base_radius,
        min_radius=min_radius
    )

    return send_file(output_path, mimetype="image/png")

app.run(host="0.0.0.0", port=5000)