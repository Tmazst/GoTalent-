import click
import re
from .extensions import db
from .models import Role, User, Category, PlatformSetting, AuditLog

ROLES = ("applicant", "reviewer", "finance", "admin", "super_admin")
CATEGORIES = ("Entrepreneurship and Business","Music","Arts and Creative Industries","Film and Media","Sports","Agriculture","Technology and Innovation","Education and Skills Development","Fashion and Design","Other")
SETTINGS = {"minimum_age":16,"maximum_age":38,"currency":"SZL","registration_enabled":True,"submissions_enabled":False,"fundraising_enabled":False,"disbursements_enabled":False,"maintenance_mode":False,"platform_fee":None,"payment_fee":None,"fundraising_duration":None,"partial_disbursement":None,"refund_policy":None,"minimum_contribution":None}

def register_commands(app):
    @app.cli.command("seed")
    def seed():
        for role in ROLES:
            if not Role.query.filter_by(name=role).first(): db.session.add(Role(name=role))
        for i, name in enumerate(CATEGORIES):
            if not Category.query.filter_by(name=name).first(): db.session.add(Category(name=name, sort_order=i))
        for key, value in SETTINGS.items():
            if not PlatformSetting.query.filter_by(key=key).first(): db.session.add(PlatformSetting(key=key,value=value))
        db.session.commit()
        click.echo("Foundation records seeded.")
    @app.cli.command("create-super-admin")
    @click.option("--email", prompt=True)
    @click.option("--phone", prompt=True)
    @click.password_option()
    def create_super_admin(email, phone, password):
        email, phone = email.strip().lower(), phone.strip()
        if len(password)<12 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+",email) or not re.fullmatch(r"\+268[0-9]{8}",phone):
            raise click.ClickException("Use a valid email, +268 phone and password of at least 12 characters.")
        role = Role.query.filter_by(name="super_admin").first()
        if not role: raise click.ClickException("Run flask seed first.")
        if User.query.filter((User.email==email)|(User.phone==phone)).first(): raise click.ClickException("Account already exists.")
        user=User(email=email,phone=phone,roles=[role])
        user.set_password(password)
        db.session.add(user); db.session.flush()
        db.session.add(AuditLog(actor_id=user.id,action="create_super_admin",entity="user",entity_id=str(user.id)))
        db.session.commit()
        click.echo("Super administrator created.")
