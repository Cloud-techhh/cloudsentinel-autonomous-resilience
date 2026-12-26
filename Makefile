PYTHON ?= python3
PROJECT := cloudsentinel-resilience-platform

.PHONY: test lint validate docker-compose helm terraform kind-up kind-down local-incident

test:
	PYTHONPATH=. $(PYTHON) -m unittest discover -s tests -v

lint:
	$(PYTHON) -m compileall -q control-plane app/test-workload tests scripts

validate: lint test
	terraform -chdir=terraform fmt -check -recursive
	terraform -chdir=terraform validate

docker-compose:
	docker compose up --build -d

helm:
	helm lint helm/cloudsentinel-test-workload
	helm template $(PROJECT) helm/cloudsentinel-test-workload >/tmp/cloudsentinel-helm.yaml

terraform:
	terraform -chdir=terraform fmt -check -recursive
	terraform -chdir=terraform validate

kind-up:
	kind create cluster --name cloudsentinel-local --wait 120s || kind export kubeconfig --name cloudsentinel-local

kind-down:
	kind delete cluster --name cloudsentinel-local

local-incident:
	PYTHONPATH=. $(PYTHON) scripts/local_incident.py --actual-rto 38 --failed-requests 0
