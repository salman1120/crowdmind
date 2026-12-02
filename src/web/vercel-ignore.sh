#!/usr/bin/env bash
# Vercel Ignored Build Step: exit 0 skips the build, exit 1 builds.
# Builds whenever the comparison is unavailable so runnable changes always ship.
[ -n "$VERCEL_GIT_PREVIOUS_SHA" ] || exit 1
git diff --quiet --no-ext-diff "$VERCEL_GIT_PREVIOUS_SHA" HEAD -- \
  ':(top)src/web' \
  ':(top).github/workflows/ci.yml' \
  ':(exclude,top,glob,icase)src/web/**/*.md' \
  ':(exclude,top)src/web/docs' \
  ':(exclude,top)src/web/.env.example' \
  ':(exclude,top)src/web/.gitkeep' || exit 1
