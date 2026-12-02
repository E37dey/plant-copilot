<div dir="rtl">

# פריסת פיילוט

המסמך מתאר איך מעבירים את Plant Copilot מהדגמה על מחשב נייד לפיילוט ברשת של מתקן. כל מה שנוסף לפריסה כבוי כברירת מחדל, כך שההדגמה מתנהגת בדיוק כמו קודם. בסוף המסמך יש טבלה גלויה: מה נבדק, מה נכתב ולא נבדק מול מערכת אמיתית, ומה עדיין חסר.

## 1. איפה זה יושב ברשת

אותם אזורים כמו ב-[ARCHITECTURE.md](ARCHITECTURE.md):

| אזור | מה יושב בו | כיוון התנועה |
|---|---|---|
| רשת תפעול (OT) | PLC, SCADA, Historian | אין תנועה מהכלי לכאן |
| רשת ביניים (DMZ) | עותק Historian לקריאה בלבד, ספריית מסמכים | העתקה בכיוון אחד מ-OT |
| רשת ארגונית (IT) | Caddy, האפליקציה, oauth2-proxy, ה-SIEM | משתמשים נכנסים רק דרך Caddy ב-HTTPS |

בתוך ה-IT רק Caddy פותח פורטים (443, ו-80 להפניה). האפליקציה מאזינה על רשת Docker פנימית בלבד. זה חשוב ל-SSO: כותרות הזהות מגיעות לאפליקציה רק מ-Caddy.

בהדגמה ה-Historian הוא סימולטור בתוך התהליך. חיבור ל-Historian אמיתי דורש מתאם וסקר סיכונים לפי IEC 62443, ולא נעשה עדיין.

## 2. הקבצים

| קובץ | תפקיד |
|---|---|
| `deploy/Dockerfile` | Python 3.12 slim, משתמש לא root (uid 10001), healthcheck על `/healthz` |
| `deploy/docker-compose.yml` | האפליקציה ו-Caddy, ושירות oauth2-proxy בהערה |
| `deploy/Caddyfile` | TLS, מחיקת כותרות זהות שהדפדפן שלח, הוספת הסוד המשותף, בלוק SSO בהערה |
| `deploy/env.example` | תבנית למשתני הסביבה, ערכים לדוגמה בלבד |
| `.dockerignore` | רשימת היתר: רק `src`, `web`, `data`, `evals`, `pyproject.toml`. סודות ומצב ריצה לא נכנסים ל-image |

הפעלה:

```
cp deploy/env.example deploy/.env
# למלא את deploy/.env
docker compose -f deploy/docker-compose.yml up -d --build
```

מצב הריצה נשמר ב-volumes:

| Volume | מה יש בו |
|---|---|
| `plant-var` (`/app/var`) | עותק ה-Historian, יומן הביקורת החתום, מפתח החתימה, סוד הסשן, הזמנות עבודה, אישורים, יומן הקריאות למודל |
| `plant-docs` (`/app/data/docs`) | המסמכים ההנדסיים, כולל קבצים שהועלו |
| `plant-backups` (`/app/backups`) | ארכיוני retention |

## 3. משתני סביבה

| משתנה | ברירת מחדל | מה הוא עושה |
|---|---|---|
| `PLANT_HOST` | `127.0.0.1` | כתובת ההאזנה. ה-image קובע `0.0.0.0` |
| `PLANT_ALLOWED_HOSTS` | ריק | שמות שהשרת עונה להם (כותרת Host), מופרדים בפסיק. תמיד מותרים: `localhost`, `127.0.0.1`. הדומיין של הפריסה חייב להיות כאן |
| `PLANT_ALLOW_DEMO_USERS` | `0` | `1` = מאפשר לעלות על כתובת שאינה localhost עם משתמשי ההדגמה. רק לרשת הדגמה סגורה: הקודים שלהם כתובים ב-README |
| `PLANT_AUDIT_KEY` | קובץ ליד היומן | מפתח החתימה של יומן הביקורת. בפיילוט: להזין מבחוץ, כך שמי שמגיע לקובץ היומן לא מחזיק גם במפתח |
| `PLANT_DATA_DIR` | `data/` | מצב הריצה. ב-image: `/app/var` |
| `PLANT_MANUAL` | `data/om_manual.md` | נוהל ההפעלה. ב-image: `/app/data/om_manual.md` |
| `PLANT_BACKUP_DIR` | `backups/` | לאן retention מעביר רשומות ישנות |
| `PLANT_SESSION_SECRET` | קובץ ב-data | מפתח HMAC לטוקן הכניסה המקומי |
| `PLANT_AUDIT_KEY` | קובץ ב-data | מפתח החתימה של יומן הביקורת |
| `PLANT_OFFLINE` | `0` | `1` = בלי אינטרנט בהפעלה (עקומת ים סינתטית) |
| `PLANT_DEMO_CONTROLS` | `0` | הזזת שעון ואיפוס. בפיילוט נשאר `0` |
| `PLANT_TRUSTED_PROXY_SECRET` | ריק | מדליק SSO. סוד משותף עם Caddy, 16 תווים לפחות |
| `PLANT_SSO_GROUP_ROLES` | ריק | מיפוי קבוצות לתפקידים: `group=role;group=role` |
| `PLANT_SSO_ONLY` | `0` (בקובץ הדוגמה של הפריסה: `1`) | `1` = מכבה את הכניסה בקוד אישי כש-SSO דולק. בלי זה השרת מסרב לעלות מחוץ ל-localhost כל עוד משתמשי ההדגמה קיימים |
| `PLANT_SSO_SECRET_HEADER` | `X-Plant-Proxy-Secret` | שם כותרת הסוד |
| `PLANT_SSO_USER_HEADER` | `X-Forwarded-User` | מזהה המשתמש |
| `PLANT_SSO_NAME_HEADER` | `X-Forwarded-Preferred-Username` | שם לתצוגה וליומן. אם חסר, המזהה |
| `PLANT_SSO_GROUPS_HEADER` | `X-Forwarded-Groups` | הקבוצות |
| `PLANT_SSO_GROUPS_SEP` | `,` | מפריד הקבוצות בכותרת |
| `PLANT_AUDIT_SYSLOG` | ריק | מדליק העתק יומן ל-SIEM: `host:port`, `udp://host:port` או `tcp://host:port` |
| `PLANT_DOMAIN` | `plant.localhost` | שם האתר ב-Caddy |

שאר המשתנים (מודל, תקציב יומי, CMMS, OPC UA) מתועדים ב-README ולא השתנו.

## 4. SSO

האפליקציה לא מדברת ישירות עם ספק הזהות. oauth2-proxy עושה את ה-OIDC מול Entra ID או Keycloak, ו-Caddy שואל אותו על כל בקשה (forward_auth). אחרי כניסה מוצלחת Caddy מעביר לאפליקציה את המשתמש, השם והקבוצות בכותרות, ומוסיף את הסוד המשותף.

האפליקציה מאמינה לכותרות רק יחד עם הסוד, שמושווה בזמן קבוע (`hmac.compare_digest`). סוד שגוי או חסר: 401. קבוצה שלא ממופה לתפקיד: 403, בלי גישה בכלל. כשלמשתמש כמה קבוצות ממופות, מקבל את התפקיד הגבוה מביניהן. כל כניסת SSO נרשמת ביומן החתום כמו כניסה מקומית (`login`, `via: sso`), פעם אחת לאדם ב-12 שעות או כשהתפקיד משתנה. ניסיון שנדחה נרשם עם הסיבה, לכל היותר פעם בדקה לכל משתמש וסיבה, כדי שזיוף בכמות לא יציף את היומן.

הגדרה:

1. ברישום האפליקציה אצל ספק הזהות: redirect ל-`https://<domain>/oauth2/callback`, ו-claim של קבוצות בטוקן.
2. ב-`deploy/.env`: `OIDC_*`, `OAUTH2_PROXY_COOKIE_SECRET`, `PLANT_TRUSTED_PROXY_SECRET` ו-`PLANT_SSO_GROUP_ROLES`.
3. להוריד את ההערה משירות `oauth2-proxy` ב-compose ומשני בלוקי ה-SSO ב-Caddyfile.
4. אחרי שהכניסה עובדת: `PLANT_SSO_ONLY=1`. מאותו רגע `/api/login` מחזיר 403, `/api/users` מחזיר רשימה ריקה, וטוקנים מקומיים שהונפקו קודם לא מתקבלים.

מיפוי עם LDAP DN: הזוגות מופרדים ב-`;`, והתפקיד הוא מה שאחרי ה-`=` האחרון. למשל `cn=eng,ou=groups=engineer`.

יציאה מ-SSO היא `/oauth2/sign_out`. כפתור היציאה בממשק מוחק רק את הסשן המקומי.

## 5. Health, כותרות אבטחה ו-HTTPS

- `GET /healthz`: התהליך עונה. ה-healthcheck של Docker משתמש בו.
- `GET /readyz`: ה-Historian נפתח לקריאה ויש בו שורות, שרשרת היומן מאומתת, ותיקיית הנתונים ניתנת לכתיבה. 200 או 503. בגוף רק true או false לכל בדיקה, בלי נתיבים ובלי הודעות שגיאה.
- שתיהן מחוץ ל-`/api/`, ולכן שער הכניסה לא חל עליהן.
- כל תגובה יוצאת עם `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: same-origin` ו-`Permissions-Policy` שסוגר מצלמה, מיקרופון, מיקום, תשלום ו-USB.
- `Strict-Transport-Security` רק כשהבקשה הגיעה ב-HTTPS (או `X-Forwarded-Proto: https` מ-Caddy).
- אין Content-Security-Policy אוכף. הממשק טוען Google Fonts ו-three.js מ-CDN ומשתמש ב-inline handlers, ומדיניות קשוחה תשבור אותו. הצעד הבא הוא להגיש את הקבצים האלה מקומית, ואז להוסיף CSP.

ה-TLS מסתיים ב-Caddy. ברירת המחדל היא `tls internal` (ה-CA הפנימי של Caddy). בפיילוט אמיתי מחליפים לתעודה של הארגון.

## 6. העתק היומן ל-SIEM

עם `PLANT_AUDIT_SYSLOG` כל רשומת יומן נשלחת גם כהודעת syslog אחת (RFC 5424, facility local0). גוף ההודעה הוא הרשומה עצמה כשורת JSON, עם אותו hash ואותה חתימה, כך שב-SIEM אפשר להשוות לשרשרת המקומית. UDP כברירת מחדל, TCP עם `tcp://`.

השליחה קורית אחרי הכתיבה המקומית, מתור חסום ובחוט רקע. collector שנפל, איטי או לא נפתר לא עוצר בקשה, לא מכשיל אותה ולא משנה את השרשרת המקומית. מה שלא נשלח נספר (נשלחו, נכשלו, נזרקו) ומוצג במסך אבטחת המידע. אין תור שמור על דיסק: רשומה שאבדה בדרך שולחים שוב מהקובץ המקומי, שבו כל הרשומות נשמרות.

## 7. Retention ליומן הקריאות למודל

```
python -m plant_copilot retention --days 90 --dry-run
python -m plant_copilot retention --days 90
```

רשומות ישנות מ-N ימים עוברות לקובץ ארכיון ב-`backups/`. שום דבר לא נמחק. שורה בלי תאריך קריא נשארת. הפקודה מחזיקה את אותה נעילה בין תהליכים שבה משתמש השרת כשהוא כותב ליומן, כך ששאלה שנרשמת באמצע לא הולכת לאיבוד. כל הרצה אמיתית נרשמת ביומן החתום.

את יומן הביקורת החתום הפקודה לא מקצרת אף פעם. הוא שרשרת hash, ומחיקה של רשומות ישנות שוברת את האימות. השמירה שלו שייכת ל-SIEM או לאחסון write-once. כמה זמן לשמור, ומתי למחוק את הארכיון, זו החלטה של הארגון.

בקונטיינר:

```
docker compose -f deploy/docker-compose.yml exec app python -m plant_copilot retention --days 90
```

## 8. גיבוי

מה לגבות: ה-volume `plant-var`, ובנפרד גם `plant-docs` אם מעלים מסמכים. בתוך `plant-var` יש שני סודות: `audit_key` ו-`session_secret`. בלי `audit_key` אי אפשר לאמת את החתימות של היומן, ולכן הגיבוי שלו צריך הגנה כמו של סיסמה. אם המפתחות מוגדרים במשתני סביבה, הם בכספת הסודות של הארגון ולא בגיבוי.

קבצי SQLite לא מעתיקים כשהשרת כותב אליהם. הדרך הפשוטה: לעצור, לגבות, להפעיל.

```
docker compose -f deploy/docker-compose.yml stop app
docker run --rm -v plant-copilot_plant-var:/v:ro -v "$PWD/backups:/b" alpine:3.20 tar czf /b/plant-var-$(date +%Y%m%d).tgz -C /v .
docker compose -f deploy/docker-compose.yml start app
```

אחרי שחזור: `/readyz` צריך להחזיר `audit_chain: true`.

## 9. מה נבדק, מה לא

| נושא | מה נבדק | מה נכתב ולא נבדק מול מערכת אמיתית | מה עדיין חסר |
|---|---|---|---|
| SSO | בדיקות יחידה ו-API: כניסה מתקבלת, סוד שגוי וסוד חסר נדחים, מיפוי קבוצות, קבוצה לא ממופה בלי גישה, SSO כבוי מתעלם מהכותרות, כניסה מקומית כבויה, רישום ביומן | Caddy forward_auth ו-oauth2-proxy. לא נבדק מול ספק זהות אמיתי | MFA (באחריות ספק הזהות), יציאה מרוכזת מהממשק |
| HTTPS | כותרות האבטחה ו-HSTS לפי `X-Forwarded-Proto` בבדיקות | ה-Caddyfile לא הורץ | תעודה של הארגון, CSP אוכף |
| Health | `/healthz` ו-`/readyz` בבדיקות ובשרת מקומי | ה-healthcheck של Docker לא רץ | ניטור שמתריע על 503 |
| SIEM | שליחה ב-UDP ל-socket מקומי, אותה רשומה בדיוק, collector שנפל לא חוסם | לא נבדק מול SIEM אמיתי | אחסון write-once, תור שמור על דיסק |
| Retention | הרצה יבשה ואמיתית על תיקייה זמנית, ארכיון, היומן החתום לא נגע | לא הורץ על נתוני ההדגמה | תקופת שמירה שהארגון מחליט עליה |
| Docker | `docker compose config` עבר | ה-image לא נבנה ולא הורץ | סריקת image, חתימה, registry |
| Historian | הסימולטור, OPC UA מקומי | מתאם ל-PI Web API כתוב | חיבור ל-Historian אמיתי וסקר IEC 62443 |

</div>

## בדיקת אבטחה

ממצאי הבדיקה מ-2.12.2026, מה תוקן ומה נשאר פתוח: `docs/SECURITY_REVIEW.md`. הבדיקות שסוגרות כל ממצא: `tests/test_security.py`.
