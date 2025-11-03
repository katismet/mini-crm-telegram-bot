from db import init_db, add_user, get_user_by_tg, add_lead, get_leads

def main():
    init_db()
    add_user(12345, "testuser", "Test User")
    user = get_user_by_tg(12345)
    lead_id = add_lead(user['id'], "Проверка заявки", "high", 10000, "2025-09-01")
    leads = get_leads(user['id'])

    user_dict = dict(user) if user else None
    leads_dicts = [dict(l) for l in leads]

    print("User:")
    for k, v in user_dict.items():
        print(f"  {k}: {v}")

    print("\nLeads:")
    for l in leads_dicts:
        print(f"  #{l['id']}: {l['need_text']} | priority={l['priority']} | status={l['status']} | budget={l['budget_real']} | deadline={l['deadline']}")

if __name__ == "__main__":
    main()
