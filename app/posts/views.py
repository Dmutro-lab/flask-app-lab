from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import or_

from app import db
from app.posts import post_bp
from app.posts.forms import PostForm
from app.posts.models import Comment, Follow, Like, Post, PostCategory, Tag
from app.users.models import User

CATEGORY_NAMES = {
    "news": "Новини",
    "publication": "Публікація",
    "tech": "Технології",
    "other": "Інше",
}


def _category_value(category):
    return category.value if isinstance(category, PostCategory) else str(category)


def _populate_relationship_choices(form):
    authors = db.session.scalars(db.select(User).order_by(User.id)).all()
    tags = db.session.scalars(db.select(Tag).order_by(Tag.id)).all()
    form.author_id.choices = [(author.id, author.username) for author in authors]
    form.tags.choices = [(tag.id, tag.name) for tag in tags]


@post_bp.route("/post/create", methods=["GET", "POST"])
def create_post():
    form = PostForm()
    _populate_relationship_choices(form)
    if current_user.is_authenticated and request.method == "GET":
        form.author_id.data = current_user.id
    if form.validate_on_submit():
        author = current_user if current_user.is_authenticated else db.session.get(User, form.author_id.data)
        selected_tags = db.session.scalars(
            db.select(Tag).where(Tag.id.in_(form.tags.data))
        ).all() if form.tags.data else []
        if author is None:
            form.author_id.errors.append("Оберіть наявного користувача.")
        else:
            post = Post(
                title=form.title.data.strip(),
                content=form.content.data.strip(),
                posted=form.publish_date.data,
                category=PostCategory(form.category.data),
                is_active=form.enabled.data,
                user=author,
                tags=selected_tags,
            )
            db.session.add(post)
            db.session.commit()
            flash("Post added successfully", "success")
            return redirect(url_for("posts.all_posts"))
    return render_template("posts/add_post.html", form=form, heading="Створення поста")


@post_bp.route("/post")
def all_posts():
    page = request.args.get("page", 1, type=int)
    term = request.args.get("q", "").strip()
    query = db.select(Post).where(Post.is_active.is_(True))
    if term:
        query = query.where(or_(Post.title.ilike(f"%{term}%"), Post.content.ilike(f"%{term}%")))
    pagination = db.paginate(query.order_by(Post.posted.desc()), page=page, per_page=6, error_out=False)
    return render_template(
        "posts/posts.html", posts=pagination.items,
        pagination=pagination, category_names=CATEGORY_NAMES, term=term
    )


@post_bp.route("/post/<int:post_id>")
def detail_post(post_id):
    post = db.get_or_404(Post, post_id)
    return render_template("posts/detail_post.html", post=post, category_names=CATEGORY_NAMES)


@post_bp.route("/post/<int:post_id>/update", methods=["GET", "POST"])
def update_post(post_id):
    post = db.get_or_404(Post, post_id)
    if current_user.is_authenticated and post.user_id != current_user.id:
        abort(403)
    form = PostForm(obj=post)
    _populate_relationship_choices(form)
    if form.is_submitted() and form.validate():
        author = db.session.get(User, form.author_id.data)
        if author is None:
            form.author_id.errors.append("Оберіть наявного користувача.")
        else:
            selected_tags = db.session.scalars(
                db.select(Tag).where(Tag.id.in_(form.tags.data))
            ).all() if form.tags.data else []
            post.title = form.title.data.strip()
            post.content = form.content.data.strip()
            post.is_active = form.enabled.data
            post.posted = form.publish_date.data
            post.category = PostCategory(form.category.data)
            post.user = author
            post.tags = selected_tags
            db.session.commit()
            flash("Post updated successfully", "success")
            return redirect(url_for("posts.detail_post", post_id=post.id))
    if not form.is_submitted():
        form.enabled.data = post.is_active
        form.publish_date.data = post.posted
        form.category.data = _category_value(post.category)
        form.author_id.data = post.user_id
        form.tags.data = [tag.id for tag in post.tags]
    return render_template("posts/add_post.html", form=form, heading="Редагування поста", post=post)


@post_bp.route("/post/<int:post_id>/delete", methods=["GET", "POST"])
def delete_post(post_id):
    post = db.get_or_404(Post, post_id)
    if current_user.is_authenticated and post.user_id != current_user.id:
        abort(403)
    if request.method == "POST":
        db.session.delete(post)
        db.session.commit()
        flash("Post deleted successfully", "success")
        return redirect(url_for("posts.all_posts"))
    return render_template("posts/delete_confirm.html", post=post)


# Соціальна стрічка: власні публікації та публікації підписок
@post_bp.route("/social")
@login_required
def social_feed():
    page = request.args.get("page", 1, type=int)
    followed_ids = db.session.scalars(
        db.select(Follow.followed_id).where(Follow.follower_id == current_user.id)
    ).all()
    author_ids = [current_user.id, *followed_ids]
    pagination = db.paginate(
        db.select(Post).where(
            Post.is_active.is_(True),
            Post.user_id.in_(author_ids)
        ).order_by(Post.posted.desc()),
        page=page, per_page=5, error_out=False
    )
    return render_template(
        "posts/social_feed.html",
        posts=pagination.items,
        pagination=pagination,
        category_names=CATEGORY_NAMES
    )


@post_bp.route("/social/search")
@login_required
def social_search():
    term = request.args.get("q", "").strip()
    page = request.args.get("page", 1, type=int)
    post_query = db.select(Post).where(Post.is_active.is_(True))
    user_query = db.select(User)
    if term:
        post_query = post_query.where(
            or_(Post.title.ilike(f"%{term}%"), Post.content.ilike(f"%{term}%"))
        )
        user_query = user_query.where(User.username.ilike(f"%{term}%"))
    posts_page = db.paginate(post_query.order_by(Post.posted.desc()), page=page, per_page=5, error_out=False)
    users_page = db.paginate(user_query.order_by(User.username), page=page, per_page=5, error_out=False)
    followed_user_ids = set(db.session.scalars(
        db.select(Follow.followed_id).where(Follow.follower_id == current_user.id)
    ).all())
    return render_template(
        "posts/social_search.html", term=term,
        posts=posts_page.items, users=users_page.items,
        posts_pagination=posts_page, users_pagination=users_page,
        followed_user_ids=followed_user_ids
    )


@post_bp.route("/post/<int:post_id>/like", methods=["POST"])
@login_required
def toggle_like(post_id):
    post = db.get_or_404(Post, post_id)
    like = db.session.scalar(db.select(Like).where(
        Like.post_id == post.id, Like.user_id == current_user.id
    ))
    if like:
        db.session.delete(like)
        flash("Вподобання скасовано.", "info")
    else:
        db.session.add(Like(post_id=post.id, user_id=current_user.id))
        flash("Вам подобається ця публікація!", "success")
    db.session.commit()
    return redirect(request.referrer or url_for("posts.detail_post", post_id=post.id))


@post_bp.route("/post/<int:post_id>/comment", methods=["POST"])
@login_required
def add_comment(post_id):
    post = db.get_or_404(Post, post_id)
    content = request.form.get("content", "").strip()
    if not content or len(content) > 1000:
        flash("Коментар має містити від 1 до 1000 символів.", "danger")
    else:
        db.session.add(Comment(content=content, post=post, user=current_user))
        db.session.commit()
        flash("Коментар додано.", "success")
    return redirect(url_for("posts.detail_post", post_id=post.id))


@post_bp.route("/comment/<int:comment_id>/delete", methods=["POST"])
@login_required
def delete_comment(comment_id):
    comment = db.get_or_404(Comment, comment_id)
    if comment.user_id != current_user.id and (comment.post.user_id != current_user.id):
        abort(403)
    post_id = comment.post_id
    db.session.delete(comment)
    db.session.commit()
    flash("Коментар видалено.", "success")
    return redirect(url_for("posts.detail_post", post_id=post_id))


@post_bp.route("/users/<int:user_id>/follow", methods=["POST"])
@login_required
def toggle_follow(user_id):
    target = db.get_or_404(User, user_id)
    if target.id == current_user.id:
        flash("Не можна підписатися на власний профіль.", "warning")
        return redirect(request.referrer or url_for("posts.all_posts"))
    relation = db.session.scalar(db.select(Follow).where(
        Follow.follower_id == current_user.id,
        Follow.followed_id == target.id
    ))
    if relation:
        db.session.delete(relation)
        flash(f"Ви відписалися від {target.username}.", "info")
    else:
        db.session.add(Follow(follower_id=current_user.id, followed_id=target.id))
        flash(f"Ви підписалися на {target.username}.", "success")
    db.session.commit()
    return redirect(request.referrer or url_for("users.public_profile", username=target.username))
