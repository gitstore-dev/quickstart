# PROFILE=dev uses the local stack; PROFILE=prod adds Scylla and OIDC.
PROFILE   ?= dev
PROXY     ?= none

export GITSTORE_TAG ?= latest

PROFILE_COMPOSE_FILES = $(if $(filter prod,$(PROFILE)),-f compose.scylla.cluster.yml -f compose.oidc.yml,)
PROXY_COMPOSE_FILES = $(if $(filter caddy,$(PROXY)),-f compose.proxy.yml $(if $(filter prod,$(PROFILE)),-f compose.proxy.oidc.yml,),)

export CONFIG_FILES = /etc/gitstore/gitstore.toml$(if $(filter prod,$(PROFILE)), /etc/gitstore/prod/gitstore.prod.toml,)
export API_CONFIG_ARGS = $(foreach file,$(CONFIG_FILES),--config-file $(file))

COMPOSE = docker compose --profile local -f compose.yml -f compose.local.yml $(PROFILE_COMPOSE_FILES) $(PROXY_COMPOSE_FILES)

.PHONY: help validate up down logs ps config pull clean proxy-ca

CA_FILE ?= /tmp/gitstore-local-ca.crt

.DEFAULT_GOAL := help

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*##' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*##"}; {printf "  \033[36m%-10s\033[0m %s\n", $$1, $$2}'

validate:
	@case "$(PROFILE)" in dev|prod) ;; *) echo "PROFILE must be 'dev' or 'prod'" >&2; exit 2;; esac
	@case "$(PROXY)" in none|caddy) ;; *) echo "PROXY must be 'none' or 'caddy'" >&2; exit 2;; esac

up: validate ## Start the selected PROFILE/PROXY combo
	$(COMPOSE) up -d --build

down: validate ## Stop the stack, keep volumes
	$(COMPOSE) down

logs: validate ## Tail logs for the running combo
	$(COMPOSE) logs -f

ps: validate ## List containers for the running combo
	$(COMPOSE) ps

config: validate ## Print the fully resolved compose config for the combo
	$(COMPOSE) config

pull: validate ## Pull images for the selected combo without starting it
	$(COMPOSE) pull --ignore-buildable

clean: validate ## Stop the stack and remove its volumes (destroys repo data, signing keys, demo DB state)
	$(COMPOSE) down -v

proxy-ca: validate ## Export Caddy's public CA certificate (PROXY=caddy; CA_FILE overrides destination)
	@test "$(PROXY)" = caddy || { echo "proxy-ca requires PROXY=caddy" >&2; exit 2; }
	$(COMPOSE) cp proxy:/trust/root.crt "$(CA_FILE)"
