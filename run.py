from app import create_app

app = create_app()

if __name__ == '__main__':
    db_uri = app.config.get('SQLALCHEMY_DATABASE_URI', '')
    if db_uri.startswith('sqlite:'):
        db_name = db_uri.split('/')[-1]
    else:
        # Extract name from MySQL / TiDB URL
        db_name = db_uri.split('/')[-1].split('?')[0]
        
    print(f"\n=============================================")
    print(f" PORTAL CONNECTED WITH DATABASE: {db_name}")
    print(f"=============================================\n")
    
    app.run(debug=True, port=5000)
    # Force reload comment
