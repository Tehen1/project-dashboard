.PHONY: collect dashboard full install

install:
	pip install -r requirements.txt

collect:
	python collect.py

dashboard:
	python generate_dashboard.py

full: collect dashboard
	@echo "✅ Dashboard complet généré"
