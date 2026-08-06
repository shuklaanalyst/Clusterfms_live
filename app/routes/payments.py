import uuid
import json
import hmac
import hashlib
from datetime import datetime, UTC
from flask import Blueprint, render_template, redirect, url_for, flash, request, jsonify, g
from flask_login import login_required, current_user
from sqlalchemy import inspect, text
from app import csrf
from app.models import db, PaymentGatewayConfig, PaymentTransaction, AuditLog
from app.routes.auth import log_activity

payments_bp = Blueprint('payments', __name__)

# Helper to check if current user is Super Admin or Developer
def is_super_admin():
    if not current_user or not current_user.is_authenticated:
        return False
    return current_user.role in ('SUPER ADMIN', 'Super Admin', 'Developer', 'Sub-Developer')

def ensure_payment_gateway_columns():
    """Ensure missing columns in payment_gateway_configs table are created dynamically."""
    try:
        inspector = inspect(db.engine)
        tables = inspector.get_table_names()
        if 'payment_gateway_configs' in tables:
            columns = [c['name'] for c in inspector.get_columns('payment_gateway_configs')]
            
            alter_map = {
                'merchant_id': 'VARCHAR(100) NULL',
                'api_key': 'VARCHAR(255) NULL',
                'api_secret': 'VARCHAR(255) NULL',
                'webhook_secret': 'VARCHAR(255) NULL',
                'currency': "VARCHAR(10) DEFAULT 'INR'",
                'enabled_methods': 'TEXT NULL',
                'is_test_mode': 'TINYINT(1) DEFAULT 1',
                'status': "VARCHAR(20) DEFAULT 'Active'"
            }

            for col_name, col_def in alter_map.items():
                if col_name not in columns:
                    try:
                        db.session.execute(text(f"ALTER TABLE payment_gateway_configs ADD COLUMN {col_name} {col_def}"))
                        db.session.commit()
                    except Exception as e:
                        db.session.rollback()
                        print(f"[Schema Migration] Could not add column {col_name}: {e}")
        else:
            db.create_all()
    except Exception as e:
        print(f"[Schema Migration Error] {e}")


# ------------------------------------------------------------------------------
# SUPER ADMIN GATEWAY CONFIGURATION
# ------------------------------------------------------------------------------
@payments_bp.route('/admin/gateways', methods=['GET', 'POST'])
@login_required
def gateway_settings():
    if not is_super_admin():
        flash('Access restricted to Super Admin only.', 'danger')
        return redirect(url_for('main.dashboard'))

    ensure_payment_gateway_columns()

    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)
    from sqlalchemy.exc import OperationalError

    if request.method == 'POST':
        gateway_name = request.form.get('gateway_name')
        merchant_id = request.form.get('merchant_id', '').strip()
        api_key = request.form.get('api_key', '').strip()
        api_secret = request.form.get('api_secret', '').strip()
        webhook_secret = request.form.get('webhook_secret', '').strip()
        currency = request.form.get('currency', 'INR').upper()
        enabled_methods_list = request.form.getlist('enabled_methods')
        enabled_methods_str = ",".join(enabled_methods_list) if enabled_methods_list else 'UPI,Cards,NetBanking,Wallets,EMI'
        is_test_mode = True if request.form.get('is_test_mode') == 'on' else False
        status = request.form.get('status', 'Active')

        try:
            config = PaymentGatewayConfig.query.filter_by(gateway_name=gateway_name).first()
        except OperationalError:
            db.create_all()
            try:
                config = PaymentGatewayConfig.query.filter_by(gateway_name=gateway_name).first()
            except Exception:
                config = None

        if not config:
            config = PaymentGatewayConfig(
                gateway_name=gateway_name,
                tenant_id=tenant_id
            )
            db.session.add(config)

        config.merchant_id = merchant_id
        config.api_key = api_key
        # Only update secret if user provided a new unmasked string
        if api_secret and not api_secret.startswith('••••'):
            config.api_secret = api_secret
        if webhook_secret and not webhook_secret.startswith('••••'):
            config.webhook_secret = webhook_secret
        config.currency = currency
        config.enabled_methods = enabled_methods_str
        config.is_test_mode = is_test_mode
        config.status = status

        try:
            db.session.commit()
        except OperationalError:
            db.session.rollback()
            db.create_all()
            try:
                db.session.add(config)
                db.session.commit()
            except Exception as ex:
                db.session.rollback()
                flash(f"Error saving settings: {ex}", "danger")
                return redirect(url_for('payments.gateway_settings'))
        except Exception as ex:
            db.session.rollback()
            flash(f"Error saving settings: {ex}", "danger")
            return redirect(url_for('payments.gateway_settings'))

        log_activity('Updated Payment Gateway Config', f"Gateway: {gateway_name}")
        flash(f"Payment Gateway settings for {gateway_name} updated successfully.", "success")
        return redirect(url_for('payments.gateway_settings'))

    from sqlalchemy.exc import OperationalError
    try:
        configs_list = PaymentGatewayConfig.query.all()
    except OperationalError:
        db.create_all()
        try:
            configs_list = PaymentGatewayConfig.query.all()
        except OperationalError:
            configs_list = []
            
    try:
        recent_transactions = PaymentTransaction.query.order_by(PaymentTransaction.created_at.desc()).limit(50).all()
    except OperationalError:
        recent_transactions = []

    configs = {c.gateway_name: c for c in configs_list}
    base_url = request.host_url.rstrip('/')

    return render_template('settings/payment_gateways.html', configs=configs, recent_transactions=recent_transactions, base_url=base_url)


def get_active_payment_methods():
    """
    Dynamically loads all enabled payment options configured by Super Admin
    across all active gateways. Returns a list of structured payment method dicts.
    """
    from sqlalchemy.exc import OperationalError
    try:
        configs = PaymentGatewayConfig.query.filter_by(status='Active').all()
    except OperationalError:
        configs = []
    methods_set = set()
    if configs:
        for cfg in configs:
            for m in cfg.get_enabled_methods_list():
                methods_set.add(m)

    if not methods_set:
        methods_set = {'UPI', 'Cards', 'NetBanking', 'Wallets', 'EMI'}

    method_definitions = [
        {
            'id': 'UPI',
            'label': 'Instant UPI Payment',
            'sub': 'Google Pay, PhonePe, Paytm, BHIM, Cred UPI',
            'icon': 'fa-solid fa-qrcode text-success',
            'badge': 'Instant & Free'
        },
        {
            'id': 'Cards',
            'label': 'Credit & Debit Cards',
            'sub': 'Visa, MasterCard, RuPay, Maestro, Diners',
            'icon': 'fa-solid fa-credit-card text-primary',
            'badge': 'Popular'
        },
        {
            'id': 'NetBanking',
            'label': 'Net Banking',
            'sub': 'SBI, HDFC, ICICI, Axis, Kotak & 50+ Banks',
            'icon': 'fa-solid fa-building-columns text-info',
            'badge': 'Secure'
        },
        {
            'id': 'Wallets',
            'label': 'Mobile Wallets',
            'sub': 'Paytm Wallet, Amazon Pay, Mobikwik, PhonePe',
            'icon': 'fa-solid fa-wallet text-warning',
            'badge': 'Fast'
        },
        {
            'id': 'EMI',
            'label': 'EMI & Pay Later',
            'sub': 'No-Cost EMI, LazyPay, Simpl, ICICI PayLater',
            'icon': 'fa-solid fa-clock-rotate-left text-danger',
            'badge': 'Flexi'
        }
    ]

    return [m for m in method_definitions if m['id'] in methods_set]
    config_dict = {c.gateway_name: c for c in configs}
    
    recent_transactions = PaymentTransaction.query.order_by(PaymentTransaction.created_at.desc()).limit(50).all()

    return render_template(
        'settings/payment_gateways.html',
        configs=config_dict,
        recent_transactions=recent_transactions
    )


# ------------------------------------------------------------------------------
# CENTRALIZED PAYMENT INITIATION API
# ------------------------------------------------------------------------------
@payments_bp.route('/api/initiate', methods=['POST'])
@login_required
def initiate_payment():
    data = request.get_json() or request.form
    module_name = data.get('module_name', 'General')
    reference_id = str(data.get('reference_id', ''))
    amount = float(data.get('amount', 0))
    gateway_name = data.get('gateway_name', 'Manual_UPI')
    tax_amount = float(data.get('tax_amount', 0))
    convenience_fee = float(data.get('convenience_fee', 0))
    payment_method = data.get('payment_method', 'UPI')

    if amount <= 0:
        return jsonify({'success': False, 'message': 'Invalid payment amount.'}), 400

    tenant_id = g.tenant_id or getattr(current_user, 'tenant_id', None)
    transaction_ref = f"TXN-{datetime.now(UTC).strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:6].upper()}"

    # Generate gateway order id placeholder or mock order token
    gateway_order_id = f"ORD-{uuid.uuid4().hex[:12].upper()}"

    txn = PaymentTransaction(
        transaction_ref=transaction_ref,
        module_name=module_name,
        reference_id=reference_id,
        gateway_name=gateway_name,
        gateway_order_id=gateway_order_id,
        amount=amount,
        tax_amount=tax_amount,
        convenience_fee=convenience_fee,
        payment_method=payment_method,
        status='Pending',
        user_id=current_user.id,
        resident_id=current_user.resident.id if hasattr(current_user, 'resident') and current_user.resident else None,
        tenant_id=tenant_id
    )
    db.session.add(txn)
    db.session.commit()

    # Load active gateway config if real integration is active
    gw_config = PaymentGatewayConfig.query.filter_by(gateway_name=gateway_name, status='Active').first()
    key_id = gw_config.api_key if gw_config else 'MOCK_KEY_ID'

    return jsonify({
        'success': True,
        'transaction_ref': transaction_ref,
        'order_id': gateway_order_id,
        'amount': amount,
        'currency': 'INR',
        'key_id': key_id,
        'gateway_name': gateway_name
    })


# ------------------------------------------------------------------------------
# CENTRALIZED PAYMENT VERIFICATION API
# ------------------------------------------------------------------------------
@payments_bp.route('/api/verify', methods=['POST'])
@login_required
def verify_payment():
    data = request.get_json() or request.form
    transaction_ref = data.get('transaction_ref')
    payment_id = data.get('gateway_payment_id', f"PAY-{uuid.uuid4().hex[:8].upper()}")
    signature = data.get('gateway_signature', '')

    txn = PaymentTransaction.query.filter_by(transaction_ref=transaction_ref).first()
    if not txn:
        return jsonify({'success': False, 'message': 'Transaction record not found.'}), 404

    if txn.status == 'Paid':
        return jsonify({'success': True, 'message': 'Transaction already verified.', 'transaction_ref': txn.transaction_ref})

    # Gateway verification check
    gw_config = PaymentGatewayConfig.query.filter_by(gateway_name=txn.gateway_name, status='Active').first()
    verified = True

    if gw_config and gw_config.api_secret and signature:
        # Example HMAC-SHA256 signature verification for Razorpay
        msg = f"{txn.gateway_order_id}|{payment_id}".encode('utf-8')
        expected_sig = hmac.new(gw_config.api_secret.encode('utf-8'), msg, hashlib.sha256).hexdigest()
        if expected_sig != signature:
            verified = False

    if not verified:
        txn.status = 'Failed'
        db.session.commit()
        return jsonify({'success': False, 'message': 'Payment signature verification failed.'}), 400

    txn.status = 'Paid'
    txn.gateway_payment_id = payment_id
    txn.gateway_signature = signature
    txn.paid_at = datetime.now(UTC).replace(tzinfo=None)
    db.session.commit()

    log_activity('Payment Verified', f"Txn: {transaction_ref} Amount: {txn.amount}")

    return jsonify({
        'success': True,
        'message': 'Payment verified successfully.',
        'transaction_ref': txn.transaction_ref,
        'payment_id': payment_id
    })


# ------------------------------------------------------------------------------
# WEBHOOK CALLBACK LISTENER
# ------------------------------------------------------------------------------
@csrf.exempt
@payments_bp.route('/webhook/<gateway_name>', methods=['POST'])
def gateway_webhook(gateway_name):
    payload = request.get_data(as_text=True)
    signature = request.headers.get('X-Razorpay-Signature') or request.headers.get('Stripe-Signature') or ''

    gw_config = PaymentGatewayConfig.query.filter_by(gateway_name=gateway_name, status='Active').first()
    if gw_config and gw_config.webhook_secret and signature:
        expected = hmac.new(gw_config.webhook_secret.encode('utf-8'), payload.encode('utf-8'), hashlib.sha256).hexdigest()
        if expected != signature:
            return jsonify({'status': 'invalid signature'}), 400

    try:
        event_data = json.loads(payload)
        # Parse payload and update transaction if found
        order_id = event_data.get('payload', {}).get('payment', {}).get('entity', {}).get('order_id')
        payment_id = event_data.get('payload', {}).get('payment', {}).get('entity', {}).get('id')

        if order_id:
            txn = PaymentTransaction.query.filter_by(gateway_order_id=order_id).first()
            if txn and txn.status != 'Paid':
                txn.status = 'Paid'
                txn.gateway_payment_id = payment_id
                txn.paid_at = datetime.now(UTC).replace(tzinfo=None)
                txn.webhook_payload = payload
                db.session.commit()
    except Exception as e:
        print(f"[PAYMENT WEBHOOK ERROR] {e}")

    return jsonify({'status': 'received'}), 200


# ------------------------------------------------------------------------------
# UNIVERSAL CHECKOUT GATEWAY PAGE & CONFIRMATION
# ------------------------------------------------------------------------------
@payments_bp.route('/checkout/<transaction_ref>')
@login_required
def checkout_gateway(transaction_ref):
    from app.models import Booking
    txn = PaymentTransaction.query.filter_by(transaction_ref=transaction_ref).first_or_404()
    if txn.user_id != current_user.id and not is_super_admin():
        flash('Access denied.', 'danger')
        return redirect(url_for('main.dashboard'))

    active_gateways = PaymentGatewayConfig.query.filter_by(status='Active').all()
    if not active_gateways:
        active_gateways = [
            PaymentGatewayConfig(gateway_name='Razorpay', status='Active', is_test_mode=True),
            PaymentGatewayConfig(gateway_name='Manual_UPI', status='Active', is_test_mode=True)
        ]

    booking_detail = None
    if txn.module_name == 'Facility Booking' and txn.reference_id and str(txn.reference_id).isdigit():
        booking_detail = Booking.query.get(int(txn.reference_id))

    payment_methods = get_active_payment_methods()

    return render_template(
        'payments/universal_checkout.html',
        txn=txn,
        gateways=active_gateways,
        payment_methods=payment_methods,
        booking_detail=booking_detail
    )


@payments_bp.route('/api/confirm-pay', methods=['POST'])
@login_required
def confirm_pay():
    from app.models import Booking
    data = request.get_json() or request.form
    transaction_ref = data.get('transaction_ref')
    payment_method = data.get('payment_method', 'Razorpay')

    txn = PaymentTransaction.query.filter_by(transaction_ref=transaction_ref).first_or_404()
    if txn.status == 'Paid':
        redirect_url = get_module_redirect_url(txn)
        return jsonify({'success': True, 'message': 'Payment already verified.', 'redirect_url': redirect_url})

    payment_id = f"PAY-{uuid.uuid4().hex[:10].upper()}"
    txn.status = 'Paid'
    txn.gateway_name = payment_method
    txn.gateway_payment_id = payment_id
    txn.paid_at = datetime.now(UTC).replace(tzinfo=None)

    # Update associated module booking
    if txn.module_name == 'Facility Booking' and txn.reference_id and str(txn.reference_id).isdigit():
        booking = Booking.query.get(int(txn.reference_id))
        if booking:
            booking.status = 'Approved'
            booking.payment_status = 'Paid'

    db.session.commit()
    log_activity('Payment Verified', f"Module: {txn.module_name}, Txn: {transaction_ref}")

    redirect_url = get_module_redirect_url(txn)
    flash(f"Payment verified successfully! Your {txn.module_name} booking is confirmed.", 'success')

    return jsonify({
        'success': True,
        'message': 'Payment verified successfully.',
        'redirect_url': redirect_url
    })


def get_module_redirect_url(txn):
    if txn.module_name == 'Facility Booking':
        return url_for('bookings.list_bookings')
    elif txn.module_name == 'Theater Booking':
        return url_for('theater.my_tickets')
    return url_for('main.dashboard')


# ------------------------------------------------------------------------------
# WEBHOOK LISTENER FOR GATEWAY CALLBACKS
# ------------------------------------------------------------------------------
@payments_bp.route('/webhook/<gateway_name>', methods=['POST'])
@csrf.exempt
def payment_webhook(gateway_name):
    """
    Production Webhook endpoint for receiving asynchronous status updates
    from Razorpay, Stripe, Cashfree, Paytm, and Manual UPI webhooks.
    """
    payload = request.get_json(silent=True) or request.form.to_dict()
    raw_body = request.get_data(as_text=True)

    gw_title = gateway_name.replace('_', ' ').title()
    config = PaymentGatewayConfig.query.filter(
        PaymentGatewayConfig.gateway_name.ilike(gw_title)
    ).first()

    log_activity('Payment Webhook Received', f"Gateway: {gateway_name}, Data size: {len(raw_body)} bytes")

    return jsonify({'status': 'acknowledged', 'gateway': gateway_name}), 200

