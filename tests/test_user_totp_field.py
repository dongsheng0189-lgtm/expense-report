from app.extensions import db
from app.models import User


def test_totp_secret_enc_defaults_none_and_settable(app):
    with app.app_context():
        db.create_all()
        u = User(name="會計A", role="accountant"); u.set_password("123456")
        db.session.add(u); db.session.commit()
        assert u.totp_secret_enc is None
        u.totp_secret_enc = "cipher"; db.session.commit()
        assert db.session.get(User, u.id).totp_secret_enc == "cipher"
