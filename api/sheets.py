import os
import json
import asyncio
import gspread_asyncio
import gspread
from google.auth.exceptions import GoogleAuthError
from google.oauth2.service_account import Credentials
from datetime import datetime

def get_creds():
    creds_json_str = os.environ.get("GOOGLE_CREDENTIALS")
    if not creds_json_str:
        raise ValueError("GOOGLE_CREDENTIALS env var is missing or empty")
        
    # Some platforms escape newlines in JSON env vars
    # And some pass literal newlines which breaks strict JSON parsing
    creds_json_str = creds_json_str.replace('\\n', '\n')
    creds_dict = json.loads(creds_json_str, strict=False)
    
    # Ensure private_key has proper newlines for Google Auth
    if 'private_key' in creds_dict:
        creds_dict['private_key'] = creds_dict['private_key'].replace('\\n', '\n')
        
    creds = Credentials.from_service_account_info(creds_dict)
    scoped = creds.with_scopes([
        "https://spreadsheets.google.com/feeds",
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive",
    ])
    return scoped

agcm = gspread_asyncio.AsyncioGspreadClientManager(get_creds)

async def append_payment_to_sheet(date_str: str, student_name: str, amount: int, method_raw: str, tab_name: str = None, transfer_source: str = ""):
    sheet_id = os.environ.get("GOOGLE_SHEET_ID")
    if not tab_name:
        tab_name = os.environ.get("GOOGLE_SHEET_TAB_NAME", "Оплаты Манташяна")
    
    if not sheet_id:
        return False, "GOOGLE_SHEET_ID is not configured"
        
    try:
        # Pre-validate creds to catch parsing errors early
        _ = get_creds()

        client = await agcm.authorize()
        spreadsheet = await client.open_by_key(sheet_id)
        worksheet = await spreadsheet.worksheet(tab_name)
        
        # Parse month from date (e.g. 18.09.2026 -> 9)
        month = ""
        try:
            dt = datetime.strptime(date_str, "%d.%m.%Y")
            month = str(dt.month)
        except:
            pass
            
        cash_income = amount if method_raw == 'n' else ""
        cashless_income = amount if method_raw in ('b.n', 'c') else ""
        if method_raw == 'c':
            src_clean = (transfer_source or "").strip()
            transfer_note = f"Перевод на карту ({src_clean})" if src_clean else "Перевод на карту"
        else:
            transfer_note = ""
        
        # Format:
        # A: ""
        # B: Month
        # C: Date
        # D: Приход
        # E: Student Name
        # F: Cash Income (Наличные)
        # G: Cash Expense (empty)
        # H: Сальдо (empty, usually auto-calculated)
        # I: Cashless Income (Безналичные)
        # J: Cashless Expense (empty)
        # L: Note ("Перевод на карту" for card transfers)
        
        row_data_ag = [
            "",               # A
            month,            # B
            date_str,         # C
            "Приход",         # D
            student_name,     # E
            cash_income,      # F
            "",               # G
        ]
        
        # Fetch only columns C:E to find the real last row with data faster
        records = await worksheet.get_values("C:E")
        
        last_row_with_data = 0
        for i, row in enumerate(records):
            # Check if there's any text in Date (C), Type (D), or Name (E)
            if any(str(cell).strip() for cell in row):
                last_row_with_data = i + 1
                
        next_row = last_row_with_data + 1
        
        if cashless_income != "":
            # Update columns A:G, column I (and L for card transfers) concurrently without touching formulas in column H
            updates = [
                worksheet.update(
                    values=[row_data_ag],
                    range_name=f"A{next_row}:G{next_row}",
                    value_input_option='USER_ENTERED'
                ),
                worksheet.update(
                    values=[[cashless_income]],
                    range_name=f"I{next_row}:I{next_row}",
                    value_input_option='USER_ENTERED'
                ),
            ]
            if transfer_note:
                updates.append(
                    worksheet.update(
                        values=[[transfer_note]],
                        range_name=f"L{next_row}:L{next_row}",
                        value_input_option='USER_ENTERED'
                    )
                )
            await asyncio.gather(*updates)
        else:
            # Update columns A through G
            await worksheet.update(
                values=[row_data_ag],
                range_name=f"A{next_row}:G{next_row}",
                value_input_option='USER_ENTERED'
            )
        return True, f"Success (row {next_row})"
    except gspread.exceptions.WorksheetNotFound:
        msg = f"Вкладка '{tab_name}' не найдена в таблице Google Sheets"
        print(f"Sheets Error: {msg}")
        return False, msg
    except gspread.exceptions.SpreadsheetNotFound:
        msg = f"Документ Google Sheets ({sheet_id}) не найден или у бота нет к нему доступа"
        print(f"Sheets Error: {msg}")
        return False, msg
    except gspread.exceptions.APIError as e:
        msg = f"Ошибка API Google Sheets (возможно, лимит запросов): {e}"
        print(f"Sheets Error: {msg}")
        return False, msg
    except GoogleAuthError as e:
        msg = f"Ошибка авторизации Google (Credentials): {e}"
        print(f"Sheets Error: {msg}")
        return False, msg
    except ValueError as e:
        msg = f"Ошибка конфигурации: {e}"
        print(f"Sheets Error: {msg}")
        return False, msg
    except Exception as e:
        msg = f"Внутренняя ошибка при записи в ДДС: {str(e)}"
        print(f"Error appending to Google Sheets: {e}")
        return False, msg

async def get_last_h_value(tab_name: str):
    sheet_id = os.environ.get("GOOGLE_SHEET_ID")
    if not sheet_id:
        return False, "GOOGLE_SHEET_ID is not configured"
        
    try:
        _ = get_creds()
        client = await agcm.authorize()
        spreadsheet = await client.open_by_key(sheet_id)
        worksheet = await spreadsheet.worksheet(tab_name)
        
        h_values = await worksheet.col_values(8)
        non_empty = [v for v in h_values if v.strip()]
        
        if non_empty:
            val = non_empty[-1]
            cleaned = val.replace(" ", "").replace("\xa0", "").replace(",", ".")
            try:
                num = float(cleaned)
                if num.is_integer():
                    return True, int(num)
                return True, num
            except ValueError:
                return True, val
        else:
            return True, 0
            
    except gspread.exceptions.WorksheetNotFound:
        return False, f"Не найдена вкладка '{tab_name}' в таблице."
    except gspread.exceptions.SpreadsheetNotFound:
        return False, "Таблица по указанному ID не найдена."
    except GoogleAuthError as e:
        return False, "Ошибка авторизации Google."
    except gspread.exceptions.APIError as e:
        return False, f"API Error: {str(e)}"
    except Exception as e:
        return False, f"Unexpected error: {str(e)}"

async def update_payment_in_sheet_to_zero(row_index: int, tab_name: str = None):
    sheet_id = os.environ.get("GOOGLE_SHEET_ID")
    if not tab_name:
        tab_name = os.environ.get("GOOGLE_SHEET_TAB_NAME", "Оплаты Манташяна")
    
    if not sheet_id:
        return False, "GOOGLE_SHEET_ID is not configured"
        
    try:
        client = await agcm.authorize()
        spreadsheet = await client.open_by_key(sheet_id)
        worksheet = await spreadsheet.worksheet(tab_name)
        
        await worksheet.update(
            values=[[0]],
            range_name=f"F{row_index}:F{row_index}",
            value_input_option='USER_ENTERED'
        )
        await worksheet.update(
            values=[[0]],
            range_name=f"I{row_index}:I{row_index}",
            value_input_option='USER_ENTERED'
        )
        return True, ""
    except Exception as e:
        return False, str(e)


async def append_expense_to_sheet(date_str: str, reason: str, amount: int, tab_name: str = None, operation_id: str = ""):
    sheet_id = os.environ.get("GOOGLE_SHEET_ID")
    if not tab_name:
        tab_name = os.environ.get("GOOGLE_SHEET_TAB_NAME", "Оплаты Манташяна")
    
    if not sheet_id:
        return False, "GOOGLE_SHEET_ID is not configured"
        
    try:
        # Pre-validate creds to catch parsing errors early
        _ = get_creds()

        client = await agcm.authorize()
        spreadsheet = await client.open_by_key(sheet_id)
        worksheet = await spreadsheet.worksheet(tab_name)

        # Column M stores the idempotency key; existing ledger columns remain untouched.
        marked_row = None
        if operation_id:
            markers = await worksheet.get_values("M:M")
            for i, row in enumerate(markers, start=1):
                if row and row[0] == operation_id:
                    marked_row = i
                    break
        
        # Parse month from date (e.g. 18.09.2026 -> 9)
        month = ""
        try:
            dt = datetime.strptime(date_str, "%d.%m.%Y")
            month = str(dt.month)
        except:
            pass
            
        row_data_ag = [
            "",               # A
            month,            # B
            date_str,         # C
            "Расход",         # D
            reason,           # E
            "",               # F
            amount,           # G
        ]
        
        # Fetch all values to find the real last row with data
        records = await worksheet.get_values()
        
        last_row_with_data = 0
        for i, row in enumerate(records):
            # Check if there's any text in Date (C), Type (D), or Name (E)
            has_data = False
            for col_idx in [2, 3, 4]:
                if col_idx < len(row) and str(row[col_idx]).strip():
                    has_data = True
                    break
            if has_data:
                last_row_with_data = i + 1
                
        next_row = marked_row or (last_row_with_data + 1)
        
        # Update columns A through G
        if operation_id:
            await worksheet.update(values=[[operation_id]], range_name=f"M{next_row}:M{next_row}", value_input_option='RAW')
        await worksheet.update(
            values=[row_data_ag],
            range_name=f"A{next_row}:G{next_row}",
            value_input_option='USER_ENTERED'
        )
        return True, f"Success (row {next_row})"
    except Exception as e:
        msg = f"Ошибка: {e}"
        print(f"Sheets Error: {msg}")
        return False, msg
