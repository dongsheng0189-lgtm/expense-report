from flask import Blueprint, request, jsonify
from app.auth.decorators import role_required
from app.learning import service

learning_bp = Blueprint("learning", __name__, url_prefix="/reconcile/learning")


@learning_bp.get("")
@role_required("accountant")
def list_learning():
    return jsonify(status="ok", groups=service.list_grouped())


@learning_bp.post("/pin")
@role_required("accountant")
def pin_learning():
    d = request.get_json(silent=True) or {}
    ok = service.pin(d.get("keyword"), d.get("category_id"))
    return (jsonify(status="ok"), 200) if ok else (jsonify(status="error", message="bad input"), 400)


@learning_bp.post("/unpin")
@role_required("accountant")
def unpin_learning():
    d = request.get_json(silent=True) or {}
    ok = service.unpin(d.get("keyword"), d.get("category_id"))
    return (jsonify(status="ok"), 200) if ok else (jsonify(status="error", message="bad input"), 400)


@learning_bp.delete("/row")
@role_required("accountant")
def delete_learning_row():
    d = request.get_json(silent=True) or {}
    ok = service.delete_row(d.get("keyword"), d.get("category_id"))
    return (jsonify(status="ok"), 200) if ok else (jsonify(status="error", message="bad input"), 400)


@learning_bp.delete("/keyword")
@role_required("accountant")
def delete_learning_keyword():
    d = request.get_json(silent=True) or {}
    ok = service.delete_keyword(d.get("keyword"))
    return (jsonify(status="ok"), 200) if ok else (jsonify(status="error", message="bad input"), 400)
