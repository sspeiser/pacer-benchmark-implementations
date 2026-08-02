# -*- coding: utf-8 -*-
"""Add instructor field to CourseRun and create CourseRunInstructor model."""

from __future__ import unicode_literals

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('courses', '0010_testresult_points_to_score'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # Add instructor FK and timestamps to CourseRun
        migrations.AddField(
            model_name='courserun',
            name='instructor',
            field=models.ForeignKey(
                blank=True,
                help_text='Primary instructor responsible for this course run',
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='instructed_course_runs',
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name='courserun',
            name='created_at',
            field=models.DateTimeField(auto_now_add=True),
        ),
        migrations.AddField(
            model_name='courserun',
            name='updated_at',
            field=models.DateTimeField(auto_now=True),
        ),
        # Create CourseRunInstructor model
        migrations.CreateModel(
            name='CourseRunInstructor',
            fields=[
                ('id', models.AutoField(
                    auto_created=True,
                    primary_key=True,
                    serialize=False,
                    verbose_name='ID',
                )),
                ('assigned_at', models.DateTimeField(auto_now_add=True)),
                ('course_run', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='course_run_instructors',
                    to='courses.courserun',
                )),
                ('user', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='course_run_instructorships',
                    to=settings.AUTH_USER_MODEL,
                )),
            ],
            options={
                'verbose_name': 'course run instructor',
                'verbose_name_plural': 'course run instructors',
                'db_table': 'course_run_instructors',
                'ordering': ['-assigned_at'],
                'unique_together': {('user', 'course_run')},
            },
        ),
        migrations.AddIndex(
            model_name='courseruninstructor',
            index=models.Index(
                fields=['user', 'course_run'],
                name='course_run__user_id_7f693e_idx',
            ),
        ),
    ]
