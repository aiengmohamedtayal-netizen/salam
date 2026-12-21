from __future__ import annotations

import html
import logging
import smtplib
import ssl
from email.header import Header
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr
from typing import Any

from app.config import settings

logger = logging.getLogger("amal.email")


def generate_otp_html(code: str, name: str = "") -> str:
    safe_name = html.escape(name.strip())
    safe_code = html.escape(code.strip())
    greeting = f"مرحباً بك، {safe_name} 👋" if safe_name else "مرحباً بك في أمل 👋"

    digit_cells = "".join(
        f"""
        <td style="padding:0 4px;">
          <div style="width:42px;height:54px;line-height:54px;text-align:center;background:#ffffff;border:1px solid #dfd3f6;border-radius:12px;font-family:'Courier New',Consolas,monospace;font-size:28px;font-weight:800;color:#4c1d95;box-shadow:0 2px 8px rgba(76,29,149,0.08);user-select:all;">
            {ch}
          </div>
        </td>"""
        for ch in safe_code
    )

    return f"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>رمز التحقق - منصة أمل</title>
</head>
<body style="margin:0;padding:24px 12px;background-color:#f2eefb;font-family:'Cairo','Segoe UI',Tahoma,Arial,sans-serif;color:#1e1233;direction:rtl;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="max-width:560px;margin:0 auto;background-color:#ffffff;border-radius:24px;overflow:hidden;border:1px solid #e6dcf7;box-shadow:0 16px 42px rgba(76,29,149,0.12);">
    <tr>
      <td align="center" style="background-color:#4c1d95;background-image:linear-gradient(135deg,#3b1675 0%,#6332ab 55%,#8b5cf6 100%);padding:32px 24px 28px;border-bottom-left-radius:28px;border-bottom-right-radius:28px;">
        <table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:0 auto;">
          <tr>
            <td align="center" style="padding-bottom:6px;">
              <span style="display:inline-block;padding:5px 14px;border-radius:999px;background-color:rgba(255,255,255,0.16);border:1px solid rgba(255,255,255,0.28);color:#f5edff;font-size:12px;font-weight:700;letter-spacing:0.3px;">
                ✦ منصة أمل للوعي النفسي الذكي
              </span>
            </td>
          </tr>
          <tr>
            <td align="center">
              <div style="font-size:34px;font-weight:900;color:#ffffff;line-height:1.15;margin:4px 0 2px;">
                أمل
              </div>
              <div style="font-size:11px;font-weight:700;letter-spacing:5px;color:#e5d6ff;text-transform:uppercase;">
                AMAL PLATFORM
              </div>
            </td>
          </tr>
        </table>
      </td>
    </tr>

    <tr>
      <td align="center" style="padding:32px 24px 20px;background:linear-gradient(180deg,#ffffff 0%,#faf8ff 100%);">
        <h1 style="margin:0 0 12px;font-size:23px;font-weight:800;color:#1e1233;line-height:1.4;">
          {greeting}
        </h1>
        <p style="margin:0 auto 24px;max-width:420px;font-size:15px;line-height:1.8;color:#4a3966;">
          شكراً لاستخدامك <strong>منصة أمل</strong>. لتأكيد حسابك وإتمام عملية التسجيل، يُرجى استخدام رمز التحقق التالي (OTP) لمرة واحدة فقط:
        </p>

        <table role="presentation" dir="ltr" cellpadding="0" cellspacing="0" border="0" style="margin:0 auto 18px;padding:10px 8px;background-color:#f4effc;border:1px solid #e1d4f6;border-radius:18px;box-shadow:0 8px 24px rgba(109,40,217,0.08);">
          <tr>
            {digit_cells}
          </tr>
        </table>

        <p style="margin:0 0 24px;font-size:13px;font-weight:700;color:#5b3fa3;">
          ⏱ ينتهي الرمز خلال 10 دقائق
        </p>

        <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="max-width:420px;margin:0 auto 8px;background-color:#faf7ff;border:1px solid #e4d8f8;border-radius:999px;">
          <tr>
            <td align="center" style="padding:10px 18px;font-size:13px;color:#4a3966;font-weight:600;">
              🛡️ لا تشارك هذا الرمز مع أي شخص حفاظاً على أمان حسابك.
            </td>
          </tr>
        </table>

        <p style="margin:18px 0 0;font-size:12px;color:#7a6a96;line-height:1.6;">
          إذا لم تقم بطلب إنشاء حساب في منصة أمل، يمكنك تجاهل هذه الرسالة بأمان.
        </p>
      </td>
    </tr>

    <tr>
      <td align="center" style="padding:20px 24px;background-color:#ede6fb;background-image:linear-gradient(180deg,#f6f2fe 0%,#e5daf9 100%);border-top:1px solid #ebe2fb;">
        <div style="font-size:14px;font-weight:800;color:#4c1d95;margin-bottom:4px;">
          💜 فريق منصة أمل
        </div>
        <div style="font-size:11px;color:#6c5a8a;">
          © 2026 AMAL Platform. جميع الحقوق محفوظة.
        </div>
      </td>
    </tr>
  </table>
</body>
</html>"""


def _send_smtp_email(
    to_email: str,
    subject: str,
    plain_text: str,
    html_text: str,
    email_label: str = "email",
) -> dict[str, Any]:
    """
    Sends an email using configured SMTP provider (STARTTLS on configured port, then SSL 465).
    Falls back gracefully if credentials are missing or delivery fails.
    """
    if settings.env == "test":
        logger.info("[TEST ENV] Mocking %s dispatch", email_label)
        return {"sent": True, "mocked": True}
    if not settings.smtp_user or not settings.smtp_password:
        logger.warning("SMTP credentials are not configured; %s was not dispatched", email_label)
        return {"sent": False, "reason": "SMTP_NOT_CONFIGURED"}

    from_header = formataddr((Header(settings.smtp_from_name, "utf-8").encode(), settings.smtp_user))

    msg = MIMEMultipart("alternative")
    msg["Subject"] = Header(subject, "utf-8")
    msg["From"] = from_header
    msg["To"] = to_email

    msg.attach(MIMEText(plain_text, "plain", "utf-8"))
    msg.attach(MIMEText(html_text, "html", "utf-8"))

    # Try Port 587 (STARTTLS) first, then Port 465 (SSL)
    server_variants = [
        {"port": settings.smtp_port, "ssl": False},
        {"port": 465, "ssl": True},
    ]

    last_error: Exception | None = None
    for variant in server_variants:
        try:
            port = variant["port"]
            use_ssl = variant["ssl"]
            context = ssl.create_default_context()

            if use_ssl:
                with smtplib.SMTP_SSL(settings.smtp_host, port, context=context, timeout=10) as server:
                    server.login(settings.smtp_user, settings.smtp_password)
                    server.sendmail(settings.smtp_user, [to_email], msg.as_string())
            else:
                with smtplib.SMTP(settings.smtp_host, port, timeout=10) as server:
                    server.ehlo()
                    server.starttls(context=context)
                    server.ehlo()
                    server.login(settings.smtp_user, settings.smtp_password)
                    server.sendmail(settings.smtp_user, [to_email], msg.as_string())

            logger.info("Successfully sent %s via SMTP port %d", email_label, port)
            return {"sent": True}
        except Exception as e:
            last_error = e
            logger.warning("Failed sending %s via port %d (%s)", email_label, variant["port"], type(e).__name__)

    error_name = type(last_error).__name__ if last_error is not None else "UnknownError"
    logger.error("Could not dispatch %s (%s)", email_label, error_name)
    return {"sent": False, "reason": error_name}


def send_otp_email(to_email: str, code: str, name: str = "") -> dict[str, Any]:
    """
    Sends an OTP verification email using Gmail SMTP or configured SMTP provider.
    Falls back gracefully if credentials are missing or delivery fails.
    """
    subject = f"رمز التحقق الخاص بك في منصة أمل: {code}"
    plain_text = f"""مرحباً {name}،
رمز التحقق الخاص بك لتأكيد حسابك في منصة أمل هو: {code}
هذا الرمز صالح لمدة 10 دقائق.
إذا لم تقم بإنشاء حساب، يُرجى تجاهل هذه الرسالة.
"""
    html_text = generate_otp_html(code, name)
    return _send_smtp_email(to_email, subject, plain_text, html_text, email_label="OTP email")


def generate_password_reset_html(reset_url: str, name: str = "") -> str:
    safe_name = html.escape(name.strip())
    safe_url = html.escape(reset_url.strip(), quote=True)
    greeting = f"مرحباً، {safe_name} 👋" if safe_name else "مرحباً بك في أمل 👋"

    return f"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>إعادة تعيين كلمة المرور - منصة أمل</title>
</head>
<body style="margin:0;padding:24px 12px;background-color:#f2eefb;font-family:'Cairo','Segoe UI',Tahoma,Arial,sans-serif;color:#1e1233;direction:rtl;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="max-width:560px;margin:0 auto;background-color:#ffffff;border-radius:24px;overflow:hidden;border:1px solid #e6dcf7;box-shadow:0 16px 42px rgba(76,29,149,0.12);">
    <tr>
      <td align="center" style="background-color:#4c1d95;background-image:linear-gradient(135deg,#3b1675 0%,#6332ab 55%,#8b5cf6 100%);padding:32px 24px 28px;border-bottom-left-radius:28px;border-bottom-right-radius:28px;">
        <table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:0 auto;">
          <tr>
            <td align="center" style="padding-bottom:6px;">
              <span style="display:inline-block;padding:5px 14px;border-radius:999px;background-color:rgba(255,255,255,0.16);border:1px solid rgba(255,255,255,0.28);color:#f5edff;font-size:12px;font-weight:700;letter-spacing:0.3px;">
                ✦ منصة أمل للوعي النفسي الذكي
              </span>
            </td>
          </tr>
          <tr>
            <td align="center">
              <div style="font-size:34px;font-weight:900;color:#ffffff;line-height:1.15;margin:4px 0 2px;">
                أمل
              </div>
              <div style="font-size:11px;font-weight:700;letter-spacing:5px;color:#e5d6ff;text-transform:uppercase;">
                AMAL PLATFORM
              </div>
            </td>
          </tr>
        </table>
      </td>
    </tr>

    <tr>
      <td align="center" style="padding:32px 24px 20px;background:linear-gradient(180deg,#ffffff 0%,#faf8ff 100%);">
        <h1 style="margin:0 0 12px;font-size:23px;font-weight:800;color:#1e1233;line-height:1.4;">
          {greeting}
        </h1>
        <p style="margin:0 auto 24px;max-width:420px;font-size:15px;line-height:1.8;color:#4a3966;">
          تلقّينا طلباً لإعادة تعيين كلمة المرور لحسابك في <strong>منصة أمل</strong>. اضغط على الزر التالي لاختيار كلمة مرور جديدة:
        </p>

        <table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:0 auto 20px;">
          <tr>
            <td align="center" style="border-radius:14px;background-color:#5b21b6;background-image:linear-gradient(135deg,#5b21b6 0%,#7c3aed 100%);box-shadow:0 8px 20px rgba(91,33,182,0.25);">
              <a href="{safe_url}" target="_blank" rel="noopener noreferrer" style="display:inline-block;padding:14px 32px;font-size:15px;font-weight:800;color:#ffffff;text-decoration:none;border-radius:14px;">
                إعادة تعيين كلمة المرور
              </a>
            </td>
          </tr>
        </table>

        <p style="margin:0 0 18px;font-size:13px;font-weight:700;color:#5b3fa3;">
          ⏱ هذا الرابط صالح لمدة 30 دقيقة ولمرة واحدة فقط
        </p>

        <div style="margin:0 auto 16px;max-width:420px;padding:12px 14px;background-color:#faf7ff;border:1px solid #e4d8f8;border-radius:12px;text-align:left;direction:ltr;word-break:break-all;font-size:12px;color:#5b3fa3;">
          {safe_url}
        </div>

        <p style="margin:14px 0 0;font-size:12px;color:#7a6a96;line-height:1.6;">
          إذا لم تطلب إعادة تعيين كلمة المرور، يمكنك تجاهل هذه الرسالة بأمان ولن يتم تغيير حسابك.
        </p>
      </td>
    </tr>

    <tr>
      <td align="center" style="padding:20px 24px;background-color:#ede6fb;background-image:linear-gradient(180deg,#f6f2fe 0%,#e5daf9 100%);border-top:1px solid #ebe2fb;">
        <div style="font-size:14px;font-weight:800;color:#4c1d95;margin-bottom:4px;">
          💜 فريق منصة أمل
        </div>
        <div style="font-size:11px;color:#6c5a8a;">
          © 2026 AMAL Platform. جميع الحقوق محفوظة.
        </div>
      </td>
    </tr>
  </table>
</body>
</html>"""


def send_password_reset_email(to_email: str, reset_url: str, name: str = "") -> dict[str, Any]:
    """
    Sends a password reset link email using Gmail SMTP or configured SMTP provider.
    """
    subject = "إعادة تعيين كلمة المرور - منصة أمل"
    plain_text = f"""مرحباً {name}،
تلقّينا طلباً لإعادة تعيين كلمة المرور لحسابك في منصة أمل.
استخدم الرابط التالي لتعيين كلمة مرور جديدة (صالح لمدة 30 دقيقة ولمرة واحدة فقط):
{reset_url}

إذا لم تطلب ذلك، يمكنك تجاهل هذه الرسالة بأمان.
"""
    html_text = generate_password_reset_html(reset_url, name)
    return _send_smtp_email(to_email, subject, plain_text, html_text, email_label="password reset email")
