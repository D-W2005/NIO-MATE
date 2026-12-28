#!/usr/bin/env bash
# NIO Mate 发布构建脚本
#
# 用法:
#   ./build_release.sh                    # 构建本地镜像 niomate:latest
#   ./build_release.sh 1.2.3              # 构建 niomate:1.2.3 并打 latest 标签
#   ./build_release.sh 1.2.3 --push       # 构建并推送到 registry
#   ./build_release.sh --registry ghcr.io/yourname/niomate 1.2.3 --push
#
# 环境变量:
#   REGISTRY   默认 ghcr.io
#   IMAGE_NAME 默认 niomate
#   PLATFORMS  默认 linux/amd64,linux/arm64（NAS 通常 amd64；Mac 本地构建可只用本地架构）

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# 解析参数
VERSION=""
REGISTRY="${REGISTRY:-ghcr.io}"
IMAGE_NAME="${IMAGE_NAME:-niomate}"
PUSH=0
PLATFORMS="${PLATFORMS:-linux/amd64,linux/arm64}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --push) PUSH=1; shift ;;
    --registry) REGISTRY="$2"; shift 2 ;;
    --image) IMAGE_NAME="$2"; shift 2 ;;
    --platforms) PLATFORMS="$2"; shift 2 ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    *)
      if [[ -z "$VERSION" ]]; then
        VERSION="$1"
      else
        echo "未知参数: $1" >&2
        exit 1
      fi
      shift
      ;;
  esac
done

# 版本号默认从 git describe 或随机生成
if [[ -z "$VERSION" ]]; then
  if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    VERSION="$(git describe --tags --always 2>/dev/null || git rev-parse --short HEAD)"
  else
    VERSION="$(date +%Y%m%d-%H%M%S)"
  fi
fi

# 构建号：时间戳 + git commit（若有）
BUILD_DATE="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
GIT_COMMIT=""
if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  GIT_COMMIT="$(git rev-parse --short HEAD 2>/dev/null || true)"
fi

IMAGE_TAG="$REGISTRY/$IMAGE_NAME:$VERSION"
LATEST_TAG="$REGISTRY/$IMAGE_NAME:latest"
LOCAL_TAG="$IMAGE_NAME:$VERSION"

echo "========================================"
echo "NIO Mate Release Build"
echo "========================================"
echo "Version:     $VERSION"
echo "Build date:  $BUILD_DATE"
echo "Git commit:  ${GIT_COMMIT:-unknown}"
echo "Image:       $IMAGE_TAG"
echo "Latest:      $LATEST_TAG"
echo "Platforms:   $PLATFORMS"
echo "Push:        $([ $PUSH -eq 1 ] && echo yes || echo no)"
echo "========================================"

# 构建参数
BUILD_ARGS=(
  --build-arg "NIOMATE_VERSION=$VERSION"
  --build-arg "NIOMATE_BUILD_DATE=$BUILD_DATE"
  --build-arg "NIOMATE_GIT_COMMIT=$GIT_COMMIT"
  --build-arg "VITE_APP_VERSION=$VERSION"
)

# 多架构构建需要 buildx
if [[ "$PLATFORMS" == *","* ]]; then
  echo ">> Building multi-platform image with buildx..."
  docker buildx build \
    --platform "$PLATFORMS" \
    "${BUILD_ARGS[@]}" \
    -t "$IMAGE_TAG" \
    -t "$LATEST_TAG" \
    $( [ $PUSH -eq 1 ] && echo "--push" || echo "--load" ) \
    .
else
  echo ">> Building single-platform image..."
  docker build \
    "${BUILD_ARGS[@]}" \
    -t "$IMAGE_TAG" \
    -t "$LATEST_TAG" \
    -t "$LOCAL_TAG" \
    .
fi

if [[ $PUSH -eq 0 && "$PLATFORMS" == *","* ]]; then
  echo ">> Multi-platform build loaded to local Docker (use --push to push to registry)"
fi

echo ""
echo "Build complete!"
echo ""
echo "To deploy on NAS/server:"
echo "  1. Set in .env or environment:"
echo "     NIOMATE_IMAGE=$IMAGE_TAG"
echo "     NIOMATE_VERSION=$VERSION"
echo "  2. Run: docker compose pull && docker compose up -d"
echo ""
echo "Or update existing deployment:"
echo "  docker pull $IMAGE_TAG"
echo "  docker tag $IMAGE_TAG niomate:latest"
echo "  cd /path/to/deploy && docker compose up -d"
